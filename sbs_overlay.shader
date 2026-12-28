// sbs_overlay — lay the two eyes of a side-by-side camera picture on top of each other in one
// mono frame (a feedback source for the synth).
//
// Lives on main's scene `camera_feedback`. That scene is canvas-sized (3840x1080) and holds the
// camera stretched over its LEFT 1920x1080: left eye in scene x 0..960, right eye in 960..1920.
// This shader writes the overlay over the left 1920x1080 and black elsewhere; a Crop filter
// after it trims the scene to 1920x1080, so a projector of the scene fills a 16:9 display.
// Set up and driven by tools/camera_feedback.py.

uniform int mode<
    string label = "Blend";
    string widget_type = "select";
    int option_0_value = 0; string option_0_label = "Average (50/50)";
    int option_1_value = 1; string option_1_label = "Add";
    int option_2_value = 2; string option_2_label = "Screen";
    int option_3_value = 3; string option_3_label = "Lighten (max)";
    int option_4_value = 4; string option_4_label = "Difference";
> = 0;

// Slides the eyes toward each other (+) or apart (-), in camera px per eye: the depth at which
// the two pictures coincide. 0 = as shot.
uniform float converge_px<
    string label = "Converge (camera px per eye)";
    string widget_type = "slider";
    float minimum = -200.0; float maximum = 200.0; float step = 0.5;
> = 0.0;

uniform float balance<
    string label = "Balance (0 = left eye only, 1 = right eye only)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.01;
> = 0.5;

uniform float gain<
    string label = "Gain";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 4.0; float step = 0.01;
> = 1.0;

// The camera picture usually sits in a window narrower than the frame (black bars at the
// sides). Stretch widens the overlay about Centre so the picture fills the frame's width:
// 1 = as shot, 1.4 = a picture 71% of the frame wide now fills it. Width only, so shapes get
// wider. `camera_feedback.py fill` measures and sets both.
uniform float stretch_x<
    string label = "Stretch width (1 = as shot)";
    string widget_type = "slider";
    float minimum = 0.5; float maximum = 3.0; float step = 0.005;
> = 1.0;

uniform float center_x<
    string label = "Centre of the stretch (0.5 = middle of the frame)";
    string widget_type = "slider";
    float minimum = 0.0; float maximum = 1.0; float step = 0.001;
> = 0.5;

float3 eye(float u, float y, float x0)
{
    // u = 0..1 across one eye; x0 = that eye's left edge in scene uv (each eye is 0.25 wide).
    if (u < 0.0 || u > 1.0)
        return float3(0.0, 0.0, 0.0);
    float half_px = 0.5 / 3840.0;
    float x = clamp(x0 + u * 0.25, x0 + half_px, x0 + 0.25 - half_px);
    float4 c = image.Sample(textureSampler, float2(x, y));
    return c.rgb * c.a;                       // keyed camera: transparent = black
}

float4 mainImage(VertData v_in) : TARGET
{
    float2 uv = v_in.uv;
    if (uv.x >= 0.5)
        return float4(0.0, 0.0, 0.0, 1.0);
    float u = center_x + (uv.x * 2.0 - 0.5) / max(stretch_x, 0.01);
    float s = converge_px / 960.0;
    float3 l = eye(u + s, uv.y, 0.0) * min(1.0, 2.0 * (1.0 - balance));
    float3 r = eye(u - s, uv.y, 0.25) * min(1.0, 2.0 * balance);
    float3 c;
    if (mode == 1)      c = l + r;
    else if (mode == 2) c = 1.0 - (1.0 - l) * (1.0 - r);
    else if (mode == 3) c = max(l, r);
    else if (mode == 4) c = abs(l - r);
    else                c = 0.5 * (l + r);
    return float4(saturate(c * gain), 1.0);
}
