package com.picoforge.linkdesk.companion;

final class ActionColors {
    static final int NORMAL = 0, HOVERED = 1, PRESSED = 2, DISABLED = 3;
    private static final int[] BLUE_FILL = {0xffe4ecff, 0xffd2e0ff, 0xffbccfff, 0xffeef1f5};
    private static final int[] BLUE_BORDER = {0xffb9c9fa, 0xff96aef2, 0xff738fe5, 0xffd6d9dd};
    private static final int[] RED_FILL = {0xfffde9e9, 0xfff9d8db, 0xfff4c7cb, 0xffeef1f5};

    static int fill(boolean danger, int state) {
        return (danger ? RED_FILL : BLUE_FILL)[state];
    }

    static int border(boolean danger, int state) {
        return danger && state != DISABLED ? 0xffffcecb : BLUE_BORDER[state];
    }

    static int ink(boolean danger, int state) {
        if (state == DISABLED) return 0xff656b72;
        return danger ? 0xffb62323 : 0xff2549f8;
    }
}
