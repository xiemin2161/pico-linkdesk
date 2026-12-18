#!/bin/bash
cd "$(dirname "$0")" || exit 1
echo 'PICO 头显 · 无线调试'
echo '调试流量未加密，只在可信 Wi-Fi 使用。首次或头显重启后请先插 USB。'
echo '1  USB 开启并连接    2  关闭无线调试    3  查看连接    4  无线重连    0  退出'
read -r -p '请选择操作  ' choice
case "$choice" in
  1) ./forge wireless on ;;
  2) ./forge wireless off ;;
  3) ./forge wireless status ;;
  4) ./forge wireless connect ;;
  *) exit 0 ;;
esac
read -r -p '按回车退出' _
