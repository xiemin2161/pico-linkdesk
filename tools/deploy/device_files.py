"""Access shared headset storage through one bound ADB transport."""
import os
from pathlib import Path
import shlex
import shutil
import stat
import tempfile


ERRORS = {
    "move": "无法移动，请检查源文件和目标文件夹权限。",
    "directory": "无法打开该目录，请刷新文件列表。",
    "link": "该路径包含符号链接，操作已停止。",
    "exists": "已有同名文件或文件夹，请更换名称。",
    "file": "该文件已移动或无法读取，请刷新文件列表。",
    "delete": "删除失败，只能删除文件和空文件夹。",
    "mkdir": "无法新建文件夹，请检查存储空间和权限。",
    "upload": "上传未完成，请检查连接和头显剩余空间。",
    "download": "下载未完成，请检查连接和文件权限。",
}

SCRIPT = r"""
fail() { printf 'linkdesk-files:%s\n' "$1" >&2; exit 1; }
action=$1
path=$2
length=$3
unset CDPATH
cd -P /sdcard 2>/dev/null || fail directory
root=$PWD
if [ "$action" = list ]; then
    parent=$path
else
    parent=
    case "$path" in */*) parent=${path%/*} ;; esac
fi
if [ -n "$parent" ]; then
    cd -P "./$parent" 2>/dev/null || fail directory
    [ "$PWD" = "$root/$parent" ] || fail link
fi
item=./${path##*/}
case "$action" in
    list)
        [ -r . ] || fail directory
        for entry in ./* ./.[!.]* ./..?*; do
            [ ! -L "$entry" ] || continue
            if [ -d "$entry" ]; then
                kind=d
                size=0
            elif [ -f "$entry" ]; then
                kind=f
                size=$(stat -c %s "$entry" 2>/dev/null) || continue
            else
                continue
            fi
            printf '%s\0%s\0%s\0' "$kind" "${entry#./}" "$size"
        done
        ;;
    move)
        [ ! -L "$item" ] || fail link
        [ -f "$item" ] || [ -d "$item" ] || fail move
        src=$PWD/${path##*/}
        cd -P "$root" || fail directory
        if [ -n "$4" ]; then
            cd -P "./$4" 2>/dev/null || fail directory
            [ "$PWD" = "$root/$4" ] || fail link
        fi
        if [ -e "$item" ] || [ -L "$item" ]; then fail exists; fi
        mv -nT "$src" "$item" 2>/dev/null || fail move
        [ ! -e "$src" ] && [ -e "$item" ] || fail move
        ;;
    mkdir|upload)
        if [ -e "$item" ] || [ -L "$item" ]; then fail exists; fi
        if [ "$action" = mkdir ]; then
            mkdir "$item" 2>/dev/null || fail mkdir
            exit 0
        fi
        staged=$(mktemp ./.linkdesk-XXXXXXXXXX 2>/dev/null) || fail upload
        trap 'rm -f "$staged"' EXIT
        trap 'exit 1' HUP INT TERM
        cat > "$staged" || fail upload
        size=$(stat -c %s "$staged" 2>/dev/null) || fail upload
        [ "$size" = "$length" ] || fail upload
        mv -nT "$staged" "$item" 2>/dev/null || fail upload
        [ ! -e "$staged" ] || fail exists
        ;;
    download|delete)
        [ ! -L "$item" ] || fail link
        if [ "$action" = download ]; then
            [ -f "$item" ] || fail file
            cat "$item" || fail download
        elif [ -f "$item" ]; then
            rm "$item" 2>/dev/null || fail delete
        elif [ -d "$item" ]; then
            rmdir "$item" 2>/dev/null || fail delete
        else
            fail delete
        fi
        ;;
esac
"""


def remote_error(output):
    return next((ERRORS[line.removeprefix("linkdesk-files:")]
                 for line in reversed(output.splitlines())
                 if line.startswith("linkdesk-files:") and line.removeprefix("linkdesk-files:") in ERRORS),
                None)


def list_items(output):
    if not output:
        return []
    fields = output.split("\0")
    if fields[-1] or (len(fields) - 1) % 3:
        raise RuntimeError("读取文件列表失败，请刷新后重试。")
    items = []
    for kind, name, size in zip(fields[0:-1:3], fields[1::3], fields[2::3]):
        if kind not in ("d", "f") or not name or not size.isascii() or not size.isdecimal():
            raise RuntimeError("读取文件列表失败，请刷新后重试。")
        items.append(dict(name=name, dir=kind == "d", size=int(size)))
    return sorted(items, key=lambda item: (not item["dir"], item["name"].casefold(), item["name"]))


def validate_path(path):
    if "\0" in path or (path and any(part in ("", ".", "..") for part in path.split("/"))):
        raise RuntimeError("头显文件路径无效。")


def run(adb, action, path, local=""):
    if action not in ("list", "upload", "download", "delete", "mkdir", "move"):
        raise RuntimeError("无法识别文件操作。")
    validate_path(path)
    if action == "move":
        validate_path(local)
        if local == path or local.startswith(path + "/"):
            raise RuntimeError("不能移动到自身或其子文件夹。")
        if local == path.rpartition("/")[0]:
            raise RuntimeError("目标与当前位置相同。")
    if not path and action != "list":
        raise RuntimeError("请选择共享存储中的文件或文件夹。")
    if action in ("upload", "download") and not local:
        raise RuntimeError("请选择本地文件路径。")

    def execute(*, length=0, **streams):
        command = shlex.join(("sh", "-c", SCRIPT, "linkdesk-files", action, path, str(length),
                              local if action == "move" else ""))
        return adb("shell", "-T", command, verify=True, **streams)

    if action == "list":
        return {"items": list_items(execute(timeout=30))}
    if action == "upload":
        try:
            path_info = os.stat(local, follow_symlinks=False)
            if not stat.S_ISREG(path_info.st_mode):
                raise RuntimeError("请选择本地普通文件。")
            with open(local, "rb") as source:
                opened = os.fstat(source.fileno())
                if not os.path.samestat(path_info, opened):
                    raise RuntimeError("本地文件已变化，请重新选择。")
                execute(timeout=3600, length=opened.st_size, source=source)
        except (OSError, ValueError) as exc:
            raise RuntimeError("无法读取本地文件，请检查文件和权限。") from exc
    elif action == "download":
        target = Path(local)
        try:
            if os.path.lexists(target):
                raise FileExistsError(local)
            with tempfile.TemporaryFile(dir=target.parent) as temporary:
                execute(timeout=3600, destination=temporary)
                temporary.seek(0)
                created = None
                try:
                    with target.open("xb") as destination:
                        created = os.fstat(destination.fileno())
                        shutil.copyfileobj(temporary, destination)
                except OSError:
                    if created is not None:
                        try:
                            if os.path.samestat(created, target.lstat()):
                                target.unlink()
                        except FileNotFoundError:
                            pass
                    raise
        except FileExistsError as exc:
            raise RuntimeError("本地已有同名文件或文件夹，请更换保存位置。") from exc
        except (OSError, ValueError) as exc:
            raise RuntimeError("无法保存到本地，请检查存储空间和目录权限。") from exc
    else:
        execute(timeout=30)
    return {}
