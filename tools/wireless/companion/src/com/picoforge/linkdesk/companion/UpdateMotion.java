package com.picoforge.linkdesk.companion;

final class UpdateMotion {
    static final long SPATIAL_CYCLE_MS = 1800;
    private static final long RISE_MS = 450;
    private static final long TURN_MS = 900;
    private static final float TRAVEL = 26f;
    private static final float CAMERA_DISTANCE = 58f;

    static float spatialOffset(long elapsed) {
        long time = elapsed % SPATIAL_CYCLE_MS;
        if (time < RISE_MS) return TRAVEL * (1 - (float) time / RISE_MS);
        if (time <= RISE_MS + TURN_MS) return 0;
        return -TRAVEL * (time - RISE_MS - TURN_MS) / RISE_MS;
    }

    static double spatialAngle(long elapsed) {
        long time = elapsed % SPATIAL_CYCLE_MS - RISE_MS;
        if (time <= 0 || time >= TURN_MS) return 0;
        return 2 * Math.PI * time / TURN_MS;
    }

    static void projectLayer(float[] matrix, float cosine, float sine, float depth) {
        // Perspective projection around the arrow's center, with its Y axis remaining upright.
        matrix[0] = cosine;
        matrix[2] = sine * depth;
        matrix[4] = 1;
        matrix[6] = -sine / CAMERA_DISTANCE;
        matrix[8] = 1 + cosine * depth / CAMERA_DISTANCE;
    }
}
