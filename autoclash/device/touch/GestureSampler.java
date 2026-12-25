import android.os.SystemClock;
import java.security.SecureRandom;

/**
 * Random sampling, Bezier interpolation, and timing helpers for touch gestures.
 */
final class GestureSampler {
    private final SecureRandom rng = new SecureRandom();

    boolean nextBoolean() {
        return rng.nextBoolean();
    }

    float nextFloat() {
        return rng.nextFloat();
    }

    int nextInt(int bound) {
        return rng.nextInt(bound);
    }

    float uniform(float low, float high) {
        if (high <= low) {
            return low;
        }
        return low + rng.nextFloat() * (high - low);
    }

    double uniformDouble(double low, double high) {
        if (high <= low) {
            return low;
        }
        return low + rng.nextDouble() * (high - low);
    }

    float gaussClamped(float mean, float sigma, float low, float high) {
        for (int attempt = 0; attempt < 16; attempt++) {
            float sample = mean + (float) (rng.nextGaussian() * sigma);
            if (sample >= low && sample <= high) {
                return sample;
            }
        }
        return uniform(low, high);
    }

    /** Exact Beta(2, 3) sample on (0, 1) via Gamma ratio (mean=0.40, mode=0.33). */
    float nextBeta23() {
        double u1 = Math.max(1e-7, rng.nextDouble());
        double u2 = Math.max(1e-7, rng.nextDouble());
        double u3 = Math.max(1e-7, rng.nextDouble());
        double u4 = Math.max(1e-7, rng.nextDouble());
        double u5 = Math.max(1e-7, rng.nextDouble());
        double g1 = -Math.log(u1) - Math.log(u2);
        double g2 = -Math.log(u3) - Math.log(u4) - Math.log(u5);
        return (float) (g1 / (g1 + g2));
    }

    int skewedInt(int low, int high) {
        if (high <= low) {
            return low;
        }
        float sample = low + nextBeta23() * (high - low);
        return Math.round(clamp(sample, low, high));
    }

    static float clamp(float value, float low, float high) {
        if (high < low) {
            return low;
        }
        return Math.max(low, Math.min(high, value));
    }

    static float cubicBezier(float t, float p0, float p1, float p2, float p3) {
        float inv = 1.0f - t;
        return inv * inv * inv * p0
            + 3.0f * inv * inv * t * p1
            + 3.0f * inv * t * t * p2
            + t * t * t * p3;
    }

    static float quadBezier(float t, float p0, float p1, float p2) {
        float inv = 1.0f - t;
        return inv * inv * p0 + 2.0f * inv * t * p1 + t * t * p2;
    }

    static void sleepUntil(long targetMs) {
        long remaining = targetMs - SystemClock.uptimeMillis();
        if (remaining > 0) {
            SystemClock.sleep(remaining);
        }
    }
}
