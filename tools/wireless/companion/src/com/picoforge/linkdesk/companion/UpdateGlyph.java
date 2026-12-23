package com.picoforge.linkdesk.companion;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.Matrix;
import android.graphics.Paint;
import android.graphics.Path;
import android.graphics.drawable.Drawable;

final class UpdateGlyph {
    private final Drawable arrow;
    private final Drawable refresh;
    private final Drawable depthArrow;
    private final Matrix projection = new Matrix();
    private final float[] projectionValues = new float[9];
    private final Paint paint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Path clip = new Path();

    UpdateGlyph(Context context) {
        arrow = context.getDrawable(context.getResources().getIdentifier("line_arrow_up", "drawable", context.getPackageName()));
        refresh = context.getDrawable(context.getResources().getIdentifier("refresh", "drawable", context.getPackageName()));
        depthArrow = arrow.getConstantState().newDrawable().mutate();
        depthArrow.setBounds(-12, -12, 12, 12);
        arrow.setBounds(4, 4, 28, 28);
        arrow.setTint(ActionColors.ink(false, ActionColors.NORMAL));
        refresh.setBounds(4, 4, 28, 28);
        refresh.setTint(ActionColors.ink(false, ActionColors.NORMAL));
        clip.addCircle(16, 16, 15, Path.Direction.CW);
    }

    void draw(Canvas canvas, float size, boolean available, boolean busy, boolean downloading,
              long startedAt, long now, float progress, int colorState) {
        long elapsed = Math.max(0L, now - startedAt);
        int outer = scale(canvas, size);
        drawDisk(canvas, colorState);
        drawSymbol(canvas, available, downloading, elapsed, false);
        drawRing(canvas, busy, progress, elapsed, colorState);
        canvas.restoreToCount(outer);
    }

    void drawSpatialDisk(Canvas canvas, float size, boolean busy, long startedAt, long now, float progress, int colorState) {
        int outer = scale(canvas, size);
        drawDisk(canvas, colorState);
        drawRing(canvas, busy, progress, Math.max(0L, now - startedAt), colorState);
        canvas.restoreToCount(outer);
    }

    void drawSpatialSymbol(Canvas canvas, float size, boolean available, boolean downloading,
                           long startedAt, long now) {
        int outer = scale(canvas, size);
        drawSymbol(canvas, available, downloading, Math.max(0L, now - startedAt), true);
        canvas.restoreToCount(outer);
    }

    private int scale(Canvas canvas, float size) {
        int outer = canvas.save();
        canvas.scale(size / 32f, size / 32f);
        return outer;
    }

    private void drawDisk(Canvas canvas, int colorState) {
        paint.setStyle(Paint.Style.FILL);
        paint.setColor(ActionColors.fill(false, colorState));
        canvas.drawCircle(16, 16, 16, paint);
    }

    private void drawSymbol(Canvas canvas, boolean available, boolean downloading, long elapsed, boolean spatial) {
        int symbols = canvas.save();
        canvas.clipPath(clip);
        if (downloading && spatial) {
            drawSpatialArrow(canvas, elapsed);
        } else if (downloading) {
            canvas.translate(0, -32 * phase(elapsed));
            arrow.draw(canvas);
            canvas.translate(0, 32);
            arrow.draw(canvas);
        } else {
            (available ? arrow : refresh).draw(canvas);
        }
        canvas.restoreToCount(symbols);
    }

    private void drawRing(Canvas canvas, boolean busy, float progress, long elapsed, int colorState) {
        paint.setStyle(Paint.Style.STROKE);
        paint.setStrokeWidth(1);
        paint.setColor(ActionColors.border(false, colorState));
        canvas.drawCircle(16, 16, 15, paint);
        if (busy) {
            paint.setColor(ActionColors.ink(false, ActionColors.NORMAL));
            paint.setStrokeWidth(2);
            float start = progress < 0 ? -90 + 360 * phase(elapsed) : -90;
            float sweep = progress < 0 ? 72 : 360 * progress;
            canvas.drawArc(1, 1, 31, 31, start, sweep, false, paint);
        }
    }

    private float phase(long elapsed) {
        return (elapsed % 1200) / 1200f;
    }

    private void drawSpatialArrow(Canvas canvas, long elapsed) {
        double angle = UpdateMotion.spatialAngle(elapsed);
        float cosine = (float) Math.cos(angle);
        float sine = (float) Math.sin(angle);
        canvas.translate(16, 16 + UpdateMotion.spatialOffset(elapsed));
        // Draw the extruded edge in back-to-front order, then the nearby face.
        int depthDirection = cosine < 0 ? -1 : 1;
        depthArrow.setTint(0xff203dc9);
        for (int layer = 5; layer >= -5; layer--) {
            if (layer == -5) depthArrow.setTint(ActionColors.ink(false, ActionColors.NORMAL));
            UpdateMotion.projectLayer(projectionValues, cosine, sine, layer * 0.36f * depthDirection);
            projection.setValues(projectionValues);
            int saved = canvas.save();
            canvas.concat(projection);
            depthArrow.draw(canvas);
            canvas.restoreToCount(saved);
        }
    }
}
