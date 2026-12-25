import android.os.SystemClock;
import android.view.MotionEvent;

/**
 * Human-like tap, swipe, and pinch gesture generators backed by MotionInjector.
 */
final class Gestures {
    private final GestureSampler sampler;
    private final MotionInjector injector;

    Gestures(GestureSampler sampler, MotionInjector injector) {
        this.sampler = sampler;
        this.injector = injector;
    }

    void tap(float x, float y, int width, int height, int requestedDwellMs) throws Exception {
        float maxX = Math.max(1f, width - 1f);
        float maxY = Math.max(1f, height - 1f);
        float startX = GestureSampler.clamp(x + sampler.uniform(-0.45f, 0.45f), 0f, maxX);
        float startY = GestureSampler.clamp(y + sampler.uniform(-0.45f, 0.45f), 0f, maxY);
        int dwellMs = requestedDwellMs > 0
            ? Math.max(18, Math.min(400, requestedDwellMs))
            : sampler.skewedInt(42, 128);

        MotionInjector.FingerProfile profile = injector.newFingerProfile();
        MotionEvent.PointerProperties[] props = new MotionEvent.PointerProperties[] { injector.makeProp(0) };
        MotionEvent.PointerCoords[] coords = new MotionEvent.PointerCoords[] { new MotionEvent.PointerCoords() };

        long downTime = SystemClock.uptimeMillis();
        injector.applyCoords(coords[0], startX, startY, profile, 0.0f, 0.0f);
        injector.send(downTime, MotionEvent.ACTION_DOWN, 1, props, coords);
        boolean active = true;
        try {
            float curX = startX;
            float curY = startY;
            float orientDrift = 0.0f;
            if (dwellMs >= 55 && sampler.nextFloat() < 0.78f) {
                int microMoves = dwellMs >= 95 ? (2 + sampler.nextInt(2)) : (1 + sampler.nextInt(2));
                // Keep total drift strictly under ~1.6px so Android never mistakes tap for drag.
                float targetDx = sampler.gaussClamped(0f, 0.55f, -1.4f, 1.4f);
                float targetDy = sampler.gaussClamped(0f, 0.55f, -1.4f, 1.4f);
                for (int step = 1; step <= microMoves; step++) {
                    float frac = (float) step / (float) (microMoves + 1);
                    long targetTime = downTime + Math.round(dwellMs * frac) + Math.round(sampler.uniform(-3f, 3f));
                    GestureSampler.sleepUntil(targetTime);
                    curX = GestureSampler.clamp(startX + targetDx * frac, 0f, maxX);
                    curY = GestureSampler.clamp(startY + targetDy * frac, 0f, maxY);
                    orientDrift += sampler.gaussClamped(0f, 0.015f, -0.04f, 0.04f);
                    injector.applyCoords(coords[0], curX, curY, profile, frac, orientDrift);
                    injector.send(downTime, MotionEvent.ACTION_MOVE, 1, props, coords);
                }
            }
            GestureSampler.sleepUntil(downTime + dwellMs);
            injector.applyCoords(coords[0], curX, curY, profile, 1.0f, orientDrift);
            injector.send(downTime, MotionEvent.ACTION_UP, 1, props, coords);
            active = false;
        } finally {
            if (active) {
                injector.send(downTime, MotionEvent.ACTION_CANCEL, 1, props, coords);
            }
        }
    }

    void swipe(float x1, float y1, float x2, float y2, int durationMs, int width, int height) throws Exception {
        float maxX = Math.max(1f, width - 1f);
        float maxY = Math.max(1f, height - 1f);
        float sx = GestureSampler.clamp(x1 + sampler.uniform(-0.45f, 0.45f), 0f, maxX);
        float sy = GestureSampler.clamp(y1 + sampler.uniform(-0.45f, 0.45f), 0f, maxY);
        float ex = GestureSampler.clamp(x2 + sampler.uniform(-0.45f, 0.45f), 0f, maxX);
        float ey = GestureSampler.clamp(y2 + sampler.uniform(-0.45f, 0.45f), 0f, maxY);

        float dx = ex - sx;
        float dy = ey - sy;
        float dist = (float) Math.hypot(dx, dy);

        // Quadratic Bezier control point with perpendicular curve capped to stay inside narrow panels.
        float ctrlX = 0.5f * (sx + ex);
        float ctrlY = 0.5f * (sy + ey);
        if (dist >= 8.0f) {
            float nx = -dy / dist;
            float ny = dx / dist;
            float bendSign = sampler.nextBoolean() ? 1.0f : -1.0f;
            float bendMag = Math.min(dist * sampler.uniform(0.025f, 0.085f), 32.0f);
            float along = sampler.uniform(0.30f, 0.70f);
            ctrlX = GestureSampler.clamp(sx + dx * along + nx * bendSign * bendMag, 1f, maxX - 1f);
            ctrlY = GestureSampler.clamp(sy + dy * along + ny * bendSign * bendMag, 1f, maxY - 1f);
        }

        int totalMs = Math.max(50, Math.min(10000, durationMs));
        int preHold = Math.min(totalMs / 6, sampler.skewedInt(10, 28));
        int postHold = Math.min(totalMs / 6, sampler.skewedInt(10, 32));
        int moveMs = Math.max(32, totalMs - preHold - postHold);

        float easeP1 = sampler.uniform(0.06f, 0.24f);
        float easeP2 = sampler.uniform(0.76f, 0.94f);

        MotionInjector.FingerProfile profile = injector.newFingerProfile();
        MotionEvent.PointerProperties[] props = new MotionEvent.PointerProperties[] { injector.makeProp(0) };
        MotionEvent.PointerCoords[] coords = new MotionEvent.PointerCoords[] { new MotionEvent.PointerCoords() };

        long downTime = SystemClock.uptimeMillis();
        injector.applyCoords(coords[0], sx, sy, profile, 0.0f, 0.0f);
        injector.send(downTime, MotionEvent.ACTION_DOWN, 1, props, coords);
        boolean active = true;
        try {
            long moveStart = downTime + preHold;
            GestureSampler.sleepUntil(moveStart);

            float jitterX = 0f;
            float jitterY = 0f;
            float orientDrift = 0f;
            long moveEnd = moveStart + moveMs;
            long cursor = moveStart;
            while (cursor < moveEnd) {
                long stepMs = Math.round(sampler.gaussClamped(16.2f, 2.2f, 11.0f, 22.0f));
                cursor = Math.min(moveEnd, cursor + stepMs);
                GestureSampler.sleepUntil(cursor);

                float rawT = (float) (cursor - moveStart) / (float) moveMs;
                float easedT = GestureSampler.clamp(GestureSampler.cubicBezier(rawT, 0f, easeP1, easeP2, 1f), 0f, 1f);
                float bx = GestureSampler.quadBezier(easedT, sx, ctrlX, ex);
                float by = GestureSampler.quadBezier(easedT, sy, ctrlY, ey);

                float fade = (float) Math.sin(Math.PI * rawT);
                jitterX = GestureSampler.clamp(jitterX * 0.55f + sampler.gaussClamped(0f, 0.45f, -1.1f, 1.1f), -1.4f, 1.4f);
                jitterY = GestureSampler.clamp(jitterY * 0.55f + sampler.gaussClamped(0f, 0.45f, -1.1f, 1.1f), -1.4f, 1.4f);
                orientDrift = GestureSampler.clamp(orientDrift + sampler.gaussClamped(0f, 0.012f, -0.03f, 0.03f), -0.18f, 0.18f);

                float px = GestureSampler.clamp(bx + jitterX * fade, 0f, maxX);
                float py = GestureSampler.clamp(by + jitterY * fade, 0f, maxY);
                injector.applyCoords(coords[0], px, py, profile, rawT, orientDrift);
                injector.send(downTime, MotionEvent.ACTION_MOVE, 1, props, coords);
            }

            GestureSampler.sleepUntil(moveEnd + postHold);
            injector.applyCoords(coords[0], ex, ey, profile, 1.0f, orientDrift);
            injector.send(downTime, MotionEvent.ACTION_UP, 1, props, coords);
            active = false;
        } finally {
            if (active) {
                injector.send(downTime, MotionEvent.ACTION_CANCEL, 1, props, coords);
            }
        }
    }

    void pinch(float centerX, float centerY, float startRadius, float endRadius,
               int durationMs, int width, int height) throws Exception {
        float maxX = Math.max(1f, width - 1f);
        float maxY = Math.max(1f, height - 1f);
        float cx = GestureSampler.clamp(centerX + sampler.uniform(-0.45f, 0.45f), 10f, maxX - 10f);
        float cy = GestureSampler.clamp(centerY + sampler.uniform(-0.45f, 0.45f), 10f, maxY - 10f);

        float maxR = Math.max(startRadius, endRadius);
        float availY = Math.max(1f, Math.min(cy - 18f, maxY - 18f - cy));

        // Keep radial symmetry around (cx, cy) so pinch zooms without panning the camera,
        // and limit tilt angle to +-12 deg so fingers stay clear of top/bottom HUD controls.
        double maxSin = Math.min(1.0, Math.max(0.0, (double) (availY - 12f)) / Math.max(1.0, (double) maxR));
        double maxAngle = Math.min(Math.toRadians(12.0), Math.asin(maxSin));
        double theta = 0.0;
        if (maxAngle >= Math.toRadians(3.0)) {
            double minAngle = Math.min(Math.toRadians(3.0), maxAngle * 0.5);
            double mag = sampler.uniformDouble(minAngle, maxAngle);
            theta = sampler.nextBoolean() ? mag : -mag;
        }
        float cosT = (float) Math.cos(theta);
        float sinT = (float) Math.sin(theta);
        float perpX = -sinT;
        float perpY = cosT;
        float arc = sampler.uniform(-10f, 10f);

        float dir0 = sampler.nextBoolean() ? -1.0f : 1.0f;
        MotionInjector.FingerProfile profile0 = injector.newFingerProfile();
        MotionInjector.FingerProfile profile1 = injector.newFingerProfile();
        MotionEvent.PointerProperties[] bothProps = new MotionEvent.PointerProperties[] {
            injector.makeProp(0), injector.makeProp(1)
        };
        MotionEvent.PointerCoords[] bothCoords = new MotionEvent.PointerCoords[] {
            new MotionEvent.PointerCoords(), new MotionEvent.PointerCoords()
        };

        int totalMs = Math.max(50, Math.min(10000, durationMs));
        int downStagger = Math.min(totalMs / 8, sampler.skewedInt(10, 35));
        int upStagger = Math.min(totalMs / 8, sampler.skewedInt(10, 35));
        int preMove = Math.min(totalMs / 10, sampler.skewedInt(8, 20));
        int postMove = Math.min(totalMs / 10, sampler.skewedInt(8, 20));
        int moveMs = Math.max(40, totalMs - downStagger - preMove - postMove);

        float easeP1 = sampler.uniform(0.08f, 0.25f);
        float easeP2 = sampler.uniform(0.75f, 0.92f);

        float f0x = GestureSampler.clamp(cx + dir0 * startRadius * cosT, 2f, maxX - 2f);
        float f0y = GestureSampler.clamp(cy + dir0 * startRadius * sinT, 2f, maxY - 2f);
        float f1x = GestureSampler.clamp(cx - dir0 * startRadius * cosT, 2f, maxX - 2f);
        float f1y = GestureSampler.clamp(cy - dir0 * startRadius * sinT, 2f, maxY - 2f);

        long downTime = SystemClock.uptimeMillis();
        injector.applyCoords(bothCoords[0], f0x, f0y, profile0, 0.0f, 0.0f);
        injector.applyCoords(bothCoords[1], f1x, f1y, profile1, 0.0f, 0.0f);

        int activeState = 0; // 0=none, 1=finger0 only, 2=both, 3=finger1 only
        injector.send(downTime, MotionEvent.ACTION_DOWN, 1,
                      new MotionEvent.PointerProperties[] { bothProps[0] },
                      new MotionEvent.PointerCoords[] { bothCoords[0] });
        activeState = 1;
        try {
            GestureSampler.sleepUntil(downTime + downStagger);
            int secondDown = MotionEvent.ACTION_POINTER_DOWN | (1 << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            injector.applyCoords(bothCoords[0], f0x, f0y, profile0, 0.06f, 0.0f);
            injector.applyCoords(bothCoords[1], f1x, f1y, profile1, 0.0f, 0.0f);
            injector.send(downTime, secondDown, 2, bothProps, bothCoords);
            activeState = 2;

            long moveStart = SystemClock.uptimeMillis() + preMove;
            GestureSampler.sleepUntil(moveStart);
            long moveEnd = moveStart + moveMs;
            long cursor = moveStart;
            float o0 = 0f;
            float o1 = 0f;
            while (cursor < moveEnd) {
                long stepMs = Math.round(sampler.gaussClamped(16.2f, 2.2f, 11.0f, 22.0f));
                cursor = Math.min(moveEnd, cursor + stepMs);
                GestureSampler.sleepUntil(cursor);

                float rawT = (float) (cursor - moveStart) / (float) moveMs;
                float easedT = GestureSampler.clamp(GestureSampler.cubicBezier(rawT, 0f, easeP1, easeP2, 1f), 0f, 1f);
                float curR = startRadius + (endRadius - startRadius) * easedT;
                float fade = (float) Math.sin(Math.PI * rawT);

                float jitterX = sampler.gaussClamped(0f, 0.35f, -0.9f, 0.9f) * fade;
                float jitterY = sampler.gaussClamped(0f, 0.35f, -0.9f, 0.9f) * fade;
                float offX = dir0 * curR * cosT + perpX * arc * fade + jitterX;
                float offY = dir0 * curR * sinT + perpY * arc * fade + jitterY;
                f0x = GestureSampler.clamp(cx + offX, 2f, maxX - 2f);
                f0y = GestureSampler.clamp(cy + offY, 2f, maxY - 2f);
                f1x = GestureSampler.clamp(cx - offX, 2f, maxX - 2f);
                f1y = GestureSampler.clamp(cy - offY, 2f, maxY - 2f);

                o0 = GestureSampler.clamp(o0 + sampler.gaussClamped(0f, 0.012f, -0.03f, 0.03f), -0.18f, 0.18f);
                o1 = GestureSampler.clamp(o1 + sampler.gaussClamped(0f, 0.012f, -0.03f, 0.03f), -0.18f, 0.18f);

                injector.applyCoords(bothCoords[0], f0x, f0y, profile0, rawT, o0);
                injector.applyCoords(bothCoords[1], f1x, f1y, profile1, rawT, o1);
                injector.send(downTime, MotionEvent.ACTION_MOVE, 2, bothProps, bothCoords);
            }

            GestureSampler.sleepUntil(moveEnd + postMove);

            int firstLift = sampler.nextBoolean() ? 1 : 0;
            int pointerUpAction = MotionEvent.ACTION_POINTER_UP | (firstLift << MotionEvent.ACTION_POINTER_INDEX_SHIFT);
            injector.applyCoords(bothCoords[0], f0x, f0y, profile0, firstLift == 0 ? 1.0f : 0.92f, o0);
            injector.applyCoords(bothCoords[1], f1x, f1y, profile1, firstLift == 1 ? 1.0f : 0.92f, o1);
            injector.send(downTime, pointerUpAction, 2, bothProps, bothCoords);
            activeState = (firstLift == 1) ? 1 : 3;

            GestureSampler.sleepUntil(SystemClock.uptimeMillis() + upStagger);
            int remaining = 1 - firstLift;
            injector.applyCoords(bothCoords[remaining],
                                 remaining == 0 ? f0x : f1x,
                                 remaining == 0 ? f0y : f1y,
                                 remaining == 0 ? profile0 : profile1,
                                 1.0f,
                                 remaining == 0 ? o0 : o1);
            injector.send(downTime, MotionEvent.ACTION_UP, 1,
                          new MotionEvent.PointerProperties[] { bothProps[remaining] },
                          new MotionEvent.PointerCoords[] { bothCoords[remaining] });
            activeState = 0;
        } finally {
            if (activeState == 2) {
                injector.send(downTime, MotionEvent.ACTION_CANCEL, 2, bothProps, bothCoords);
            } else if (activeState == 1) {
                injector.send(downTime, MotionEvent.ACTION_CANCEL, 1,
                              new MotionEvent.PointerProperties[] { bothProps[0] },
                              new MotionEvent.PointerCoords[] { bothCoords[0] });
            } else if (activeState == 3) {
                injector.send(downTime, MotionEvent.ACTION_CANCEL, 1,
                              new MotionEvent.PointerProperties[] { bothProps[1] },
                              new MotionEvent.PointerCoords[] { bothCoords[1] });
            }
        }
    }
}
