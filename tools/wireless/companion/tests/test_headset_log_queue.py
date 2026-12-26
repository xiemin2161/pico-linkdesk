"""Exercise the real formatter and outbox using deterministic platform doubles."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[4]
JAVA = Path(os.environ.get("JAVA_HOME", ROOT.parents[2] / "environment/java/temurin-17/Contents/Home")) / "bin"
PACKAGE = "com.picoforge.linkdesk.companion"
SRC = ROOT / "tools/wireless/companion/src" / PACKAGE.replace(".", "/")
WORK = ROOT / ".codex/work/ld97/log-queue"
SOURCES = {
    "Context.java": """package android.content;
public class Context {
    public static final int MODE_PRIVATE=0;
    final SharedPreferences store=new SharedPreferences();
    public SharedPreferences getSharedPreferences(String name,int mode){return store;}
}""",
    "SharedPreferences.java": """package android.content;
public class SharedPreferences {
    int owner; String lines="";
    public int getInt(String key,int fallback){return owner;}
    public String getString(String key,String fallback){return lines;}
    public SharedPreferences edit(){return this;}
    public SharedPreferences putInt(String key,int value){owner=value;return this;}
    public SharedPreferences putString(String key,String value){lines=value;return this;}
    public void apply(){}
}""",
    "JSONArray.java": """package org.json;
public class JSONArray {
    final String[] ids;
    public JSONArray(String... values){ids=values;}
    public int length(){return ids.length;}
    public String optString(int i,String fallback){return ids[i];}
}""",
    "Log.java": """package android.util;
public class Log {
    public static String latest;
    public static int i(String tag,String message){latest=message;return 0;}
}""",
    "QueueTest.java": """package com.picoforge.linkdesk.companion;
import android.content.Context;
import android.util.Log;
import org.json.JSONArray;
import java.util.*;
import static com.picoforge.linkdesk.companion.HeadsetOperation.*;
import static com.picoforge.linkdesk.companion.HeadsetOperation.Op.*;
import static com.picoforge.linkdesk.companion.HeadsetOperation.Step.*;
class Pairing {
    final int jobId;
    static Pairing bound;
    Pairing(int id){jobId=id;}
    static Pairing current(Context c){return bound;}
    boolean isActive(Context c){return this==bound;}
}
public class QueueTest {
    static String field(String line,String key) {
        for(String part:line.split(" ")) if(part.startsWith(key+"=")) return part.substring(key.length()+1);
        throw new AssertionError(key);
    }
    public static void main(String[] args){
        Context c=new Context();
        HeadsetLogQueue.install(c);
        record(HELP,OPENED);
        record(PAIR,REQUESTED);
        record(PAIR,OPENED);
        record(PAIR,APPROVED);
        String approved=Log.latest;
        Pairing peer=Pairing.bound=new Pairing(23);
        record(PAIR,SAVED);
        assert field(approved,"group").equals(field(Log.latest,"group"));
        List<String> saved=HeadsetLogQueue.batch(c,peer);
        assert saved.size()==1;
        HeadsetLogQueue.ack(c,peer,saved,new JSONArray(field(Log.latest,"id")));
        record(WIRELESS_AUTOMATIC_ENABLE,STARTED);
        record(WIRELESS_AUTOMATIC_ENABLE,WRITE_ACCEPTED);
        record(WIRELESS_AUTOMATIC_ENABLE,FAILED);
        List<String> rows=HeadsetLogQueue.batch(c,peer);
        assert rows.size()==3 && rows.get(2).equals(Log.latest);
        assert rows.stream().map(line->field(line,"group")).distinct().count()==1;
        assert rows.stream().map(line->field(line,"start")).distinct().count()==1;
        assert rows.stream().map(line->field(line,"id")).distinct().count()==3;
        for(int i=0;i<3;i++) assert field(rows.get(i),"final").equals(i==2?"1":"0");
        HeadsetLogQueue.ack(c,peer,rows,null);
        HeadsetLogQueue.install(c);
        assert rows.equals(HeadsetLogQueue.batch(c,peer));
        record(WIRELESS_AUTOMATIC_ENABLE,STARTED);
        String later=Log.latest;
        assert !field(later,"group").equals(field(rows.get(0),"group"));
        HeadsetLogQueue.ack(c,peer,rows,new JSONArray(field(rows.get(0),"id"),field(later,"id")));
        assert HeadsetLogQueue.batch(c,peer).equals(List.of(rows.get(1),rows.get(2),later));
        Pairing replacement=Pairing.bound=new Pairing(25);
        assert HeadsetLogQueue.batch(c,replacement).isEmpty();
        record(WIRELESS_MANUAL_DISABLE,OPENED);
        record(WIRELESS_MANUAL_DISABLE,CANCELED);
        HeadsetLogQueue.ack(c,peer,rows,new JSONArray(field(rows.get(1),"id")));
        assert HeadsetLogQueue.batch(c,peer).isEmpty();
        rows=HeadsetLogQueue.batch(c,replacement);
        assert rows.size()==2 && field(rows.get(1),"final").equals("1");
        assert field(rows.get(0),"group").equals(field(rows.get(1),"group"));
        for(int i=0;i<310;i++) record(HELP,COMPLETED);
        int count=0;
        while(!(rows=HeadsetLogQueue.batch(c,replacement)).isEmpty()){
            assert rows.size()<=32 && count<300;
            count+=rows.size();
            HeadsetLogQueue.ack(c,replacement,rows,new JSONArray(rows.stream()
                    .map(line->field(line,"id")).toArray(String[]::new)));
        }
        assert count==300;
        for(Step outcome:List.of(CANCELED,OPENED,FAILED,SETTINGS_OPENED)){
            record(FILE_INSTALL,REQUESTED);
            String group=field(Log.latest,"group");
            assert field(Log.latest,"final").equals("0");
            if(outcome!=CANCELED){
                record(FILE_INSTALL,APPROVED);
                assert field(Log.latest,"final").equals("0");
            }
            if(outcome==SETTINGS_OPENED){
                record(FILE_INSTALL,PERMISSION_REQUIRED);
                assert field(Log.latest,"final").equals("0");
            }
            record(FILE_INSTALL,outcome);
            assert field(Log.latest,"group").equals(group) && field(Log.latest,"final").equals("1");
        }
    }
}"""
}


class HeadsetLogQueueTest(unittest.TestCase):
    def test_file_events(self):
        spatial = ROOT / "tools/wireless/companion/spatial/src/main/java" / PACKAGE.replace(".", "/")
        activity = (spatial / "SpatialActivity.kt").read_text()
        panel = (spatial / "LinkDeskPanel.kt").read_text()
        ordinary = (SRC / "MainActivity.java").read_text()
        back = activity.split("fun backFromFiles()", 1)[1].split("internal var state", 1)[0]
        self.assertIn("record(PAGE_BACK, COMPLETED)", back)
        self.assertNotIn("record(FILE_LIST", back)
        self.assertIn("var firstRead by remember", panel)
        self.assertIn('if (action == "安装") REQUESTED else OPENED', panel)
        self.assertIn("operation == FILE_INSTALL ? REQUESTED : OPENED", ordinary)
        self.assertIn("record(FILE_LIST, COMPLETED)", ordinary)

    def test_delivery(self):
        WORK.mkdir(parents=True, exist_ok=True)
        for file, source in SOURCES.items():
            (WORK / file).write_text(source, encoding="utf-8")
        subprocess.run([JAVA / "javac", "-d", WORK, SRC / "HeadsetOperation.java",
                        SRC / "HeadsetLogQueue.java", *(WORK / file for file in SOURCES)], check=True)
        subprocess.run([JAVA / "java", "-ea", "-cp", WORK, PACKAGE + ".QueueTest"], check=True)
