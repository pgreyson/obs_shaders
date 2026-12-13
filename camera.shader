// camera — the whole stereo-camera layer in ONE pass (2026-11-18).
//
// This is sbs_align + camera_key + camera_out merged, stage for stage, with the
// same controls under the same names. Why one file: every shader pass on the
// 3840x1080 canvas costs 3-4 ms on this machine whatever it computes, and the
// rig was at 45 ms a frame against a 33 ms budget. Three passes per camera
// became one. The three source files stay in the repo as the reference for
// each stage (and for the synth chain's own "sbs align").
//
//   1. ALIGN  per-eye x/y shift + convergence, hard mask to the region both
//             eyes can see. Stereo correctness only.
//   2. KEY    luma / chroma key with hole fill. Decides what is kept; never
//             changes colour. `key_enable` off = no key (was: filter disabled).
//   3. LOOK   stereo window + feather, grading, hue concentration, opacity.
//             Alpha from the key is only ever multiplied here.
//
// Units are px of the surface the filter sits on (the camera's nested scene =
// canvas px, 1920 per eye, 2x camera px). Displayed disparity is left - right,
// + = in front of the screen. Every control at its default is a passthrough.

// ==== 1. ALIGN ============================================================
uniform float left_x<
    string label = "Left eye X offset (px)";
    string widget_type = "slider";
    float minimum = -400.0;
    float maximum = 400.0;
    float step = 0.25;
> = 0.0;

uniform float left_y<
    string label = "Left eye Y offset (px)";
    string widget_type = "slider";
    float minimum = -400.0;
    float maximum = 400.0;
    float step = 0.25;
> = 0.0;

uniform float right_x<
    string label = "Right eye X offset (px)";
    string widget_type = "slider";
    float minimum = -400.0;
    float maximum = 400.0;
    float step = 0.25;
> = 0.0;

uniform float right_y<
    string label = "Right eye Y offset (px)";
    string widget_type = "slider";
    float minimum = -400.0;
    float maximum = 400.0;
    float step = 0.25;
> = 0.0;

// CONVERGENCE: one control for where the subject sits in depth. Adds +c/2 to
// the left eye's x shift and -c/2 to the right eye's, on top of the per-eye
// trims above, so displayed disparity (left - right, px of this surface)
// changes by exactly +c. Positive brings the scene toward the viewer,
// negative pushes it back. tools/stereo_field.py converge sets this from a
// measurement so a chosen part of the subject lands on the screen plane.
uniform float convergence<
    string label = "Convergence (px)";
    string widget_type = "slider";
    float minimum = -300.0;
    float maximum = 300.0;
    float step = 0.5;
> = 0.0;

// After shifting, each eye has content the other eye lacks (the strip that
// slid in from off-frame on one side, and the area revealed on the other).
// Those pixels have no counterpart and fight fusion, so mask them in BOTH
// eyes: only the region visible to both survives. Hard edge; camera_out's
// window + vignette normally sit inside it.
uniform bool mask_common<
    string label = "Mask to common";
> = true;

// ---- mask image (2026-12-12) ------------------------------------------------
// A black & white picture in the CAMERA's own frame (the side-by-side picture as it arrives,
// before any shift or zoom, so it stays on the rig's edges whatever the alignment is).
// White = keep the camera pixel. Black = replace it by "Mask level" BEFORE the key, so with
// level 0 the key removes it and the synth shows through 100 %. Raise the level to match the
// stage's black when the key is partly open (Key amount < 1), so the patch does not show.
// tools/camera_mask.py writes a first mask (straight box edges) and reloads painted ones.
uniform bool mask_enable<
    string label = "Mask image enabled";
> = false;
uniform texture2d mask_image<
    string label = "Mask image (white keeps the camera, black covers it)";
>;
uniform float mask_level<
    string label = "Mask level";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 0.25;
    float step = 0.001;
> = 0.0;

// ==== 2. KEY ==============================================================
// Off = the whole aligned frame is kept (a lit room has no black background
// to key). The other key controls keep their values while it is off.
uniform bool key_enable<
    string label = "Key enabled";
> = true;

uniform float key_amount<
    string label = "Key amount";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 1.0;
    float step = 0.01;
> = 1.0;

uniform float key_source<
    string label = "Key source";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 2.0;
    float step = 1.0;
> = 0.0;

uniform float key_gain<
    string label = "Key gain";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 4.0;
    float step = 0.01;
> = 1.0;

uniform float key_gamma<
    string label = "Key gamma";
    string widget_type = "slider";
    float minimum = 0.2;
    float maximum = 4.0;
    float step = 0.01;
> = 1.0;

uniform float key_contrast<
    string label = "Key contrast";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 4.0;
    float step = 0.01;
> = 1.0;

uniform float key_brightness<
    string label = "Key brightness";
    string widget_type = "slider";
    float minimum = -1.0;
    float maximum = 1.0;
    float step = 0.01;
> = 0.0;

uniform float luma_min<
    string label = "Key threshold";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 1.0;
    float step = 0.001;
> = 0.07;

uniform float luma_smooth<
    string label = "Key: edge ramp width";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 0.2;
    float step = 0.001;
> = 0.012;

uniform float fill_radius<
    string label = "Fill radius (px)";
    string widget_type = "slider";
    float minimum = 0.0;
    float maximum = 120.0;
    float step = 1.0;
> = 40.0;

uniform float fill_cover<
    string label = "Fill cover";
    string widget_type = "slider";
    float minimum = 0.5;
    float maximum = 1.0;
    float step = 0.01;
> = 0.8;

uniform float fill_steps<
    string label = "Fill steps";
    string widget_type = "slider";
    float minimum = 2.0;
    float maximum = 24.0;
    float step = 1.0;
> = 10.0;

// ==== 3. LOOK =============================================================
// ---- 0. bypass -----------------------------------------------------------
// Shows the signal exactly as it arrives from the key: no window, feather,
// grading, hue work or opacity. For checking what the stage is being given.
uniform bool bypass<
    string label = "Bypass";
> = false;

// ---- 1. stereo window --------------------------------------------------
uniform float window_width<
    string label = "Window width (px)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1920.0; float step = 1.0;
> = 0.0;
uniform float window_shift<
    string label = "Window shift (px)";
    string widget_type = "slider";
    float minimum = -600.0; float maximum = 600.0; float step = 1.0;
> = 0.0;
uniform float window_offset<
    string label = "Window L/R offset (px)";
    string widget_type = "slider";
    float minimum = -400.0; float maximum = 400.0; float step = 1.0;
> = 0.0;
uniform float mask_top<
    string label = "Crop top (px)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 400.0; float step = 1.0;
> = 0.0;
uniform float mask_bottom<
    string label = "Crop bottom (px)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 400.0; float step = 1.0;
> = 0.0;
uniform float vignette<
    string label = "Edge feather (px)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 400.0; float step = 1.0;
> = 0.0;

// ---- 2. grading (1.0 / 0 = neutral) -------------------------------------
uniform float soften<
    string label = "Soften";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 0.0;
uniform float black_level<
    string label = "Black level crush";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 0.0;
uniform float gain<
    string label = "Gain";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 2.0; float step = 0.01;
> = 1.0;
uniform float contrast<
    string label = "Contrast";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 3.0; float step = 0.01;
> = 1.0;
uniform float gamma<
    string label = "Gamma";
    string widget_type = "slider";
    float minimum = 0.2; float maximum = 4.0; float step = 0.01;
> = 1.0;
uniform float brightness<
    string label = "Brightness";
    string widget_type = "slider";
    float minimum = -1.0; float maximum = 1.0; float step = 0.01;
> = 0.0;
uniform float saturation<
    string label = "Saturation";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 3.0; float step = 0.01;
> = 1.0;
uniform float hue_shift<
    string label = "Hue shift";
    string widget_type = "slider";
    float minimum = -180.0; float maximum = 180.0; float step = 0.5;
> = 0.0;

// ---- 3. hue concentration (palette_quantize, hue only) --------------------
uniform float hue_peaks<
    string label = "Hue peaks N";
    string widget_type = "slider";
    float minimum = 1.0; float maximum = 16.0; float step = 0.1;
> = 6.0;
uniform float hue_pull<
    string label = "Hue pull";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 0.0;
uniform float hue_phase<
    string label = "Hue peak phase";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 0.0;

// ---- 4. opacity ----------------------------------------------------------
uniform float opacity<
    string label = "Opacity";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 1.0;

// ---- 5. where the filter sits ----------------------------------------------
// 1 = on a canvas-wide surface (the nested scene). 2 = on the camera input itself,
// which is half the canvas width and stretched 2x by its scene item: half the
// pixels to shade. Every px slider stays in canvas px either way.
uniform float canvas_scale<
    string label = "Canvas scale";
    string widget_type = "slider";
    float minimum = 1.0; float maximum = 2.0; float step = 1.0;
> = 1.0;

// the surface size in canvas px (px sliders are converted to uv with this)
#define USZ float2(uv_size.x * canvas_scale, uv_size.y)

#define LUMA_W float3(0.299, 0.587, 0.114)
#define TAU 6.2831853

// 1 = keep the camera pixel, 0 = covered; greys in the image are a soft edge
float mask_value(float2 suv)
{
    if (!mask_enable)
        return 1.0;
    float3 m = mask_image.Sample(textureSampler, suv).rgb;
    return (m.r + m.g + m.b) / 3.0;
}

float3 mask_paint(float3 c, float2 suv)
{
    if (!mask_enable)
        return c;
    return lerp(float3(mask_level, mask_level, mask_level), c, mask_value(suv));
}

// ---- fill the frame (always on, 2026-12-11) ---------------------------------
// The camera picture must cover its whole window in BOTH eyes, whatever the per-eye shifts
// and crops are: any gap shows as a ghost frame wherever the layer is not fully keyed.
// So the picture is enlarged about each eye's centre by the smallest factor that makes
//   - each eye's shifted picture reach both sides of that eye's window, and
//   - what is left after Crop top / Crop bottom reach the top and bottom edges.
// The crops therefore cut the SOURCE (use them to remove rig edges); the rest fills the frame.
// One factor for both eyes, so the pair stays matched. Never below 1.
float fill_zoom()
{
    float W = USZ.x * 0.5;                      // one eye, canvas px
    float H = USZ.y;
    float lx = left_x + 0.5 * convergence;
    float rx = right_x - 0.5 * convergence;
    float z = 1.0;
    z = max(z, (0.5 * H + max(left_y, right_y)) / max(0.5 * H - mask_top, 1.0));
    z = max(z, (0.5 * H - min(left_y, right_y)) / max(0.5 * H - mask_bottom, 1.0));
    float ww = (window_width > 0.5) ? window_width : W;
    float cl = 0.5 * W + window_shift + 0.5 * window_offset;   // window centres, as in mainImage
    float cr = 0.5 * W + window_shift - 0.5 * window_offset;
    z = max(z, (0.5 * W + lx - (cl - 0.5 * ww)) / (0.5 * W));
    z = max(z, ((cl + 0.5 * ww) - 0.5 * W - lx) / (0.5 * W));
    z = max(z, (0.5 * W + rx - (cr - 0.5 * ww)) / (0.5 * W));
    z = max(z, ((cr + 0.5 * ww) - 0.5 * W - rx) / (0.5 * W));
    return z;
}

// ---- stage 1: the camera frame after alignment (was sbs_align's output) ----
// xyz = this pixel's camera colour before the mask image, w = the mask value there, or
// w < 0 where this eye has no source content (transparent)
float4 aligned_raw(float2 uv)
{
    float is_left = step(uv.x, 0.5);
    float lx = left_x + 0.5 * convergence;     // effective per-eye x shifts
    float rx = right_x - 0.5 * convergence;
    float2 off = float2(lerp(rx, lx, is_left),
                        lerp(right_y, left_y, is_left));

    if (mask_common) {
        // position within this eye, in px of the eye (half the surface wide)
        float2 eye_px = float2(USZ.x * 0.5, USZ.y);
        float2 p = float2((uv.x - (1.0 - is_left) * 0.5) * 2.0, uv.y) * eye_px;
        // after a shift of +d, an eye shows content on [max(0,d), W+min(0,d)];
        // the common window is the intersection over both eyes
        float x0 = max(max(0.0, lx), max(0.0, rx));
        float x1 = eye_px.x + min(min(0.0, lx), min(0.0, rx));
        float y0 = max(max(0.0, left_y), max(0.0, right_y));
        float y1 = eye_px.y + min(min(0.0, left_y), min(0.0, right_y));
        if (p.x < x0 || p.x > x1 || p.y < y0 || p.y > y1)
            return float4(0.0, 0.0, 0.0, -1.0);   // only one eye sees this: transparent
    }

    // shift content by +off pixels = sample -off pixels upstream; the fill zoom enlarges
    // the picture about this eye's centre first
    float2 ec = float2(lerp(0.75, 0.25, is_left), 0.5);
    float2 suv = ec + (uv - off / USZ - ec) / fill_zoom();

    // this eye's horizontal span
    float xmin = lerp(0.5, 0.0, is_left);
    float xmax = lerp(1.0, 0.5, is_left);

    // revealed area (no source content for this eye) -> transparent
    if (suv.x < xmin || suv.x > xmax || suv.y < 0.0 || suv.y > 1.0)
        return float4(0.0, 0.0, 0.0, -1.0);

    // keep samples half a texel inside the eye half: no wrap, no bleed
    float2 half_px = 0.5 / uv_size;
    suv.x = clamp(suv.x, xmin + half_px.x, xmax - half_px.x);
    suv.y = clamp(suv.y, half_px.y, 1.0 - half_px.y);

    return float4(image.Sample(textureSampler, suv).rgb, mask_value(suv));
}

float4 aligned(float2 uv)
{
    float4 r = aligned_raw(uv);
    if (r.w < 0.0)
        return float4(0.0, 0.0, 0.0, 0.0);
    return float4(lerp(float3(mask_level, mask_level, mask_level), r.rgb, r.w), 1.0);
}

// ---- stage 2: the key (was camera_key) -----------------------------------
float luma_of(float3 c) { return dot(c, float3(0.2126, 0.7152, 0.0722)); }
float chroma_of(float3 c) { return max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b)); }

// The quantity the key thresholds. The conditioning here touches ONLY this
// measurement; the colour that reaches the look stage is untouched.
float key_value(float3 c)
{
    c = c * key_gain;
    float ge = 1.0 / max(key_gamma, 0.01);
    c = pow(max(c, 0.0), float3(ge, ge, ge));
    c = (c - 0.5) * key_contrast + 0.5 + key_brightness;
    c = clamp(c, 0.0, 1.0);
    float l = luma_of(c);
    float k = chroma_of(c);
    if (key_source < 0.5) return l;
    if (key_source < 1.5) return k;
    return max(l, k);
}

float key_at(float2 uv)
{
    return smoothstep(luma_min, luma_min + luma_smooth, key_value(aligned(uv).rgb));
}

// Fill taps only ask "is the key >= 0.5 here?". With the luma key every step of
// key_value is monotonic per channel, so the answer follows from the raw channel
// range against one threshold worked out once per pixel (xT, see keyed()):
// brightest channel below it = no, darkest at or above it = yes. Only mixed
// pixels pay for the full key_value, and no tap pays for aligned()'s masking.
// `fast` is off for the chroma keys and for mask_common, which take key_at().
float hit_at(float2 p, float2 offuv, float xT, float xmin, float xmax, bool fast)
{
    if (!fast)
        return step(0.5, key_at(p));
    float2 ec = float2(p.x < 0.5 ? 0.25 : 0.75, 0.5);
    float2 s = ec + (p - offuv - ec) / fill_zoom();
    if (s.x < xmin || s.x > xmax || s.y < 0.0 || s.y > 1.0)
        return step(xT, 0.0);            // revealed area reads as black, as in aligned()
    float3 c = mask_paint(image.Sample(textureSampler, s).rgb, s);
    float mx = max(c.r, max(c.g, c.b));
    if (mx < xT) return 0.0;
    float mn = min(c.r, min(c.g, c.b));
    if (mn >= xT) return 1.0;
    return step(0.5, smoothstep(luma_min, luma_min + luma_smooth, key_value(c)));
}

float4 keyed(float2 uv)
{
    float4 raw = aligned_raw(uv);
    if (raw.w < 0.0)
        return float4(0.0, 0.0, 0.0, 0.0);
    float3 lvl = float3(mask_level, mask_level, mask_level);
    float4 src = float4(lerp(lvl, raw.rgb, raw.w), 1.0);
    if (!key_enable || key_amount < 0.001)
        return src;

    // The key is taken from the camera pixel itself and then cross-faded with the key of
    // the covered level by the mask value, so a grey (feathered) mask edge is a soft
    // cut-off. Keying the already darkened pixel would turn the fade back into a hard
    // edge where it crosses the threshold.
    float a = smoothstep(luma_min, luma_min + luma_smooth, key_value(raw.rgb));
    if (raw.w < 0.999) {
        float a_cov = smoothstep(luma_min, luma_min + luma_smooth, key_value(lvl));
        float Ao = lerp(1.0, a, key_amount);
        float Ac = lerp(1.0, a_cov, key_amount);
        float A = lerp(Ac, Ao, raw.w);
        float3 rgb = (raw.rgb * Ao * raw.w + lvl * Ac * (1.0 - raw.w)) / max(A, 0.0001);
        if (raw.w < 0.001 || fill_radius <= 0.5)
            return float4(rgb, A);
        a = lerp(a_cov, a, raw.w);
    }

    if (a < 0.5 && fill_radius > 0.5) {
        // this eye's horizontal span (never let rays cross the seam)
        float is_left = step(uv.x, 0.5);
        float xmin = lerp(0.5, 0.0, is_left) + 0.5 / uv_size.x;
        float xmax = lerp(1.0, 0.5, is_left) - 0.5 / uv_size.x;
        float2 px = 1.0 / USZ;
        // per-pixel constants for hit_at(): this eye's alignment shift, and the raw
        // channel value at which the luma key crosses 0.5 (key_value run backwards)
        bool fast = (key_source < 0.5) && !mask_common;
        float2 offuv = float2(lerp(right_x - 0.5 * convergence, left_x + 0.5 * convergence, is_left),
                              lerp(right_y, left_y, is_left)) * px;
        float kT = luma_min + 0.5 * luma_smooth;
        float yT = (kT - key_brightness - 0.5) / max(key_contrast, 0.001) + 0.5;
        float xT = pow(max(yT, 0.0), max(key_gamma, 0.01)) / max(key_gain, 0.0001);
        if (kT > 1.0) xT = 1e6;
        // cheap pre-test: 8 taps at the full radius. Open background far from the
        // object sees nothing and exits here (most of the frame); a pocket inside
        // the silhouette sees foreground on several sides.
        float pre = 0.0;
        float2 qd = float2(1.0, 0.0);   // direction, turned 45 degrees per tap (no trig per tap)
        for (float q = 0.0; q < 8.0; q += 1.0) {
            float2 p = uv + qd * fill_radius * px;
            qd = float2(qd.x - qd.y, qd.x + qd.y) * 0.70710678;
            p.x = clamp(p.x, xmin, xmax); p.y = clamp(p.y, 0.0, 1.0);
            pre += hit_at(p, offuv, xT, xmin, xmax, fast);
            if (pre + (7.0 - q) < 3.0) break;   // cannot reach 3 any more
        }
        if (pre < 3.0)
            return float4(src.rgb, src.a * lerp(1.0, a, key_amount));
        float hits = 0.0;
        // 16 directions around the compass (float counters: GLSL has no int*float)
        float2 dir = float2(1.0, 0.0);  // turned 22.5 degrees per direction
        for (float d = 0.0; d < 16.0; d += 1.0) {
            if (d > 0.5)
                dir = float2(dir.x * 0.92387953 - dir.y * 0.38268343, dir.x * 0.38268343 + dir.y * 0.92387953);
            float hit = 0.0;
            for (float s = 1.0; s <= 24.0; s += 1.0) {
                if (s > fill_steps) break;
                float r = fill_radius * s / fill_steps;
                float2 p = uv + dir * r * px;
                if (p.x < xmin || p.x > xmax || p.y < 0.0 || p.y > 1.0) break;
                if (hit_at(p, offuv, xT, xmin, xmax, fast) >= 0.5) { hit = 1.0; break; }
            }
            hits += hit;
        }
        if (hits / 16.0 >= fill_cover)
            a = 1.0;   // inside the silhouette: hard fill
    }
    return float4(src.rgb, src.a * lerp(1.0, a, key_amount));
}

// ---- stage 3: the look (was camera_out) ----------------------------------
// 4 bilinear corner taps at +-r: a cheap disc blur of the aligned colour (the
// key never changes colour, so this is what camera_out blurred).
float3 blur4(float2 uv, float r) {
    float2 o = r / USZ;
    return 0.25 * (aligned(uv + float2(-o.x, -o.y)).rgb
                 + aligned(uv + float2( o.x, -o.y)).rgb
                 + aligned(uv + float2(-o.x,  o.y)).rgb
                 + aligned(uv + float2( o.x,  o.y)).rgb);
}

float glsl_mod(float x, float y) { return x - y * floor(x / y); }

// Max-channel HSV hue — same formula as palette_quantize / chromadepth_bake.
float hue_of(float3 c, float delta, float cmax) {
    float h = 0.0;
    if (delta > 0.001) {
        if (cmax == c.r)
            h = glsl_mod((c.g - c.b) / delta, 6.0);
        else if (cmax == c.g)
            h = (c.b - c.r) / delta + 2.0;
        else
            h = (c.r - c.g) / delta + 4.0;
        h /= 6.0;
    }
    return h;
}

float3 hsv2rgb3(float h, float s, float v) {
    float r = clamp(abs(h * 6.0 - 3.0) - 1.0, 0.0, 1.0);
    float g = clamp(2.0 - abs(h * 6.0 - 2.0), 0.0, 1.0);
    float b = clamp(2.0 - abs(h * 6.0 - 4.0), 0.0, 1.0);
    return v * lerp(float3(1.0, 1.0, 1.0), float3(r, g, b), s);
}

float4 mainImage(VertData v_in) : TARGET
{
    float2 uv = v_in.uv;
    if (bypass)
        return keyed(uv);
    float is_left = step(uv.x, 0.5);

    // ---- 1. stereo window + feather (alpha only)
    float fade = 1.0;
    if (window_width > 0.5 || mask_top > 0.5 || mask_bottom > 0.5 || vignette > 0.5) {
        float2 eye_px = float2(USZ.x * 0.5, USZ.y);
        float2 p = float2((uv.x - (1.0 - is_left) * 0.5) * 2.0, uv.y) * eye_px;
        float x0 = 0.0;
        float x1 = eye_px.x;
        if (window_width > 0.5) {
            float c = eye_px.x * 0.5 + window_shift + (is_left > 0.5 ? 0.5 : -0.5) * window_offset;
            x0 = c - window_width * 0.5;
            x1 = c + window_width * 0.5;
        }
        // Crop top / bottom cut the source and the rest is enlarged to fill (fill_zoom),
        // so the window always runs the full height
        float y0 = 0.0;
        float y1 = eye_px.y;
        if (p.x < x0 || p.x > x1 || p.y < y0 || p.y > y1)
            return float4(0.0, 0.0, 0.0, 0.0);   // outside the window: transparent
        if (vignette > 0.5) {
            float v = vignette;
            fade = clamp((p.x - x0) / v, 0.0, 1.0) * clamp((x1 - p.x) / v, 0.0, 1.0)
                 * clamp((p.y - y0) / v, 0.0, 1.0) * clamp((y1 - p.y) / v, 0.0, 1.0);
            fade = fade * fade * (3.0 - 2.0 * fade);   // smoothstep
        }
    }

    float4 src = keyed(uv);
    if (src.a <= 0.0)
        return float4(0.0, 0.0, 0.0, 0.0);
    float3 c = src.rgb;

    // ---- 2. grading
    if (soften > 0.001) {
        float3 b = blur4(uv, 0.5 + 1.5 * soften);
        c = lerp(c, b, soften);
    }
    if (black_level > 0.001) {
        float bl = black_level * 0.3;
        c = max(c - bl, 0.0) / (1.0 - bl);
    }
    c = c * gain;
    c = (c - 0.5) * contrast + 0.5;
    c = clamp(c, 0.0, 1.0);
    if (abs(gamma - 1.0) > 0.001) {
        float ge = 1.0 / max(gamma, 0.01);
        c = pow(c, float3(ge, ge, ge));
    }
    c = clamp(c + brightness, 0.0, 1.0);
    if (abs(saturation - 1.0) > 0.001) {
        float y = dot(c, LUMA_W);
        c = clamp(y + (c - y) * saturation, 0.0, 1.0);
    }
    float ang = hue_shift * (TAU / 360.0);
    if (abs(ang) > 0.0001) {
        // rotate around the luma axis (YIQ), as synth_color does
        float i = dot(c, float3(0.596, -0.274, -0.322));
        float q = dot(c, float3(0.211, -0.523, 0.312));
        float y2 = dot(c, LUMA_W);
        float ca = cos(ang);
        float sa = sin(ang);
        float i2 = i * ca - q * sa;
        float q2 = i * sa + q * ca;
        c = float3(y2 + 0.956 * i2 + 0.621 * q2,
                   y2 - 0.272 * i2 - 0.647 * q2,
                   y2 - 1.106 * i2 + 1.703 * q2);
        c = clamp(c, 0.0, 1.0);
    }

    // ---- 3. hue concentration: iterated flow up a von Mises comb (see
    // palette_quantize.shader for the model), then a rigid phase rotation.
    bool phase_active = (hue_phase > 0.001 && hue_phase < 0.999);
    if (hue_pull > 0.001 || phase_active) {
        float cmax = max(c.r, max(c.g, c.b));
        float cmin = min(c.r, min(c.g, c.b));
        float delta = cmax - cmin;
        float h = hue_of(c, delta, cmax);
        float s = delta / max(cmax, 1e-5);
        float v = cmax;
        if (hue_pull > 0.001) {
            float n = max(hue_peaks, 1e-3);
            #define HUE_STEP { float th_ = TAU * n * h; h = h - hue_pull * sin(th_) / (TAU * n); }
            HUE_STEP
            HUE_STEP
            HUE_STEP
            // the flow concentrates but never fully converges: the top of the
            // range blends in a nearest-peak snap with a narrow AA band
            float snap_amt = smoothstep(0.75, 1.0, hue_pull);
            if (snap_amt > 0.001) {
                float hn = h * n;
                float cell = floor(hn);
                float u = hn - cell;
                float aa = 0.04;
                float hs = (cell + smoothstep(0.5 - aa, 0.5 + aa, u)) / n;
                h = lerp(h, hs, snap_amt);
            }
        }
        h = frac(h + hue_phase);
        c = clamp(hsv2rgb3(h, s, v), 0.0, 1.0);
    }
    // ---- 4. opacity (alpha from the key is preserved, only scaled)
    return float4(c, src.a * fade * opacity);
}
