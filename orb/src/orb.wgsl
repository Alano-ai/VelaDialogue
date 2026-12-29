// The framebuffer stores premultiplied, display-encoded color for composition and layered windows.
struct Orb {
    motion: vec4f, // phase, energy, scale, inverse radius
    deep: vec4f,
    core: vec4f,
    light: vec4f,
    accent: vec4f,
    state: vec4f, // listening, thinking, speaking, loading
}
@group(0) @binding(0) var<uniform> orb: Orb;

struct Vertex {
    @builtin(position) pos: vec4f,
    @location(0) uv: vec2f,
}

@vertex fn vertex(@builtin(vertex_index) i: u32) -> Vertex {
    let p = vec2f(f32((i << 1u) & 2u), f32(i & 2u)) * 2.0 - 1.0;
    return Vertex(vec4f(p, 0.0, 1.0), p);
}

fn spin(p: vec2f, a: f32) -> vec2f {
    let c = cos(a);
    let s = sin(a);
    return vec2f(c*p.x-s*p.y, s*p.x+c*p.y);
}

fn glow(p: vec2f, size: vec2f) -> f32 {
    let v = p / size;
    return exp(-dot(v,v));
}

fn line(d: f32, width: f32) -> f32 {
    return exp(-abs(d) / width);
}

// A folded translucent sheet with a narrow luminous contour and fine silk threads.
fn silk(p: vec2f, t: f32, seed: f32, energy: f32, color: vec3f, px: f32) -> vec3f {
    let x = p.x;
    let u = 2.8*x + t + seed;
    let w = sin(1.85*x - t*0.67 + 2.1*seed);
    let a = (0.245 + 0.095*energy)*sin(u + 0.58*w) + 0.105*w;
    let b = a + 0.35*sin(2.45*x - t*0.72 + seed) + 0.12*sin(u*0.56);
    let width = sqrt((b-a)*(b-a)+0.0025);
    let f = (p.y - 0.5*(a+b))/width;
    let edge = abs(p.y-a);
    let soft = exp(-3.3*f*f);
    let stripes = pow(0.5 + 0.5*cos(53.0*f+seed), 3.0);
    let thread = stripes*smoothstep(20.0,38.0,width/px);
    let body = soft*(0.19 + 0.23*thread) + 0.20*line(edge,0.049) + 0.12*line(p.y-b,0.023);
    let rim = line(edge, max(px*0.73,0.003))*(0.52+0.34*w);
    return color*body + mix(color,vec3f(1.0),0.52)*rim;
}

@fragment fn fragment(input: Vertex) -> @location(0) vec4f {
    let t = orb.motion.x;
    let e = orb.motion.y;
    let px = orb.motion.w;
    let listen = orb.state.x;
    let think = orb.state.y;
    let speak = orb.state.z;
    let search = think + orb.state.w;
    let deep = orb.deep.xyz;
    let core = orb.core.xyz;
    let light = orb.light.xyz;
    let accent = orb.accent.xyz;
    let raw = input.uv * (1.38 / orb.motion.z);
    let theta = atan2(raw.y,raw.x+0.000001);
    let wave = 0.012*e*(sin(4.0*theta+t*3.0)+0.54*sin(7.0*theta-4.0*t));
    let p = raw/(1.0+wave);
    let r = length(p);
    let coverage = 1.0-smoothstep(1.0-px,1.0+px,r);
    let halo = (0.34+0.17*e)*exp(-10.0*max(r-1.0,0.0))*(1.0-smoothstep(1.13,1.28,r));
    let haze = mix(core,light,0.24+0.2*sin(theta+t))*halo;
    if (coverage == 0.0) { return vec4f(haze,halo) * orb.deep.w; }

    let z = sqrt(max(0.0,1.0-r*r));
    let normal = vec3f(p,z);
    let lens = p * (1.0 + 0.40*(1.0-z) - 0.36*exp(-24.0*(1.0-r)));
    let q = spin(lens, 0.17*sin(0.51*t) + 0.38*think*sin(t));
    let a = 0.22*sin(t*0.74);
    var col = deep*0.66 + core*(0.04+0.19*z);
    col += core * glow(q-vec2f(-0.40+a,0.37),vec2f(0.72,0.61))*0.62;
    col += accent * glow(q-vec2f(0.23,-0.61+a),vec2f(0.57,0.32)) * 0.80;
    col += light * glow(q-vec2f(-0.54,0.48+a),vec2f(0.38,0.39)) * 0.44;
    col += light * glow(q-vec2f(0.52-a,-0.26),vec2f(0.34,0.26)) * (0.2+0.42*e);

    let flow = t*0.83;
    let shift = 0.06*sin(t);
    let s0 = silk(spin(q,-0.34+a)+vec2f(0.0,0.07),flow,1.1,e,accent,px);
    let s1 = silk(spin(q,0.38)+vec2f(0.0,-0.15+shift),-flow,2.4,e,light,px);
    let s2 = silk(spin(q,0.02-a)+vec2f(0.0,0.13+shift),flow,0.3,e,mix(light,accent,0.45),px);
    col += (s0*0.85 + s1*0.82 + s2*0.95) * (0.87+0.45*e)*smoothstep(0.0,0.33,z);
    let ripple = 0.5+0.5*cos(21.0*r-5.0*t);
    col += light * listen * e * pow(ripple,5.0)*0.16;
    col += accent * speak * e * glow(q,vec2f(0.58,0.3))*0.48;
    col = col/(vec3f(0.83)+0.30*col);
    col *= 0.48+0.52*smoothstep(0.0,0.48,z);

    // Curved softbox reflection, caustic at the lower rim, and moving search glint.
    let h = spin(p,-0.58);
    let cap = h.y - 0.82 + h.x*h.x*0.58;
    col += vec3f(0.76,0.89,1.0) * glow(vec2f(h.x,cap),vec2f(0.29,0.059))*0.32;
    col += vec3f(0.94,0.98,1.0) * glow(vec2f(h.x+0.06,cap),vec2f(0.14,0.017))*0.58;
    col += vec3f(0.68,0.84,1.0)*glow(vec2f(h.x-0.20,cap),vec2f(0.055,0.012))*0.70;
    let spec = max(dot(normal,normalize(vec3f(-0.47,0.60,0.64))),0.0);
    col += vec3f(0.83,0.95,1.0)*pow(spec,18.0)*0.21;
    let lower = max(dot(p,vec2f(0.38,-0.92)),0.0);
    col += mix(accent,light,0.6) * pow(lower,4.0) * line(r-0.925,0.029)*0.88;
    let side = spin(p,0.31);
    col += light * glow(side-vec2f(0.894,0.03),vec2f(0.019,0.20))*0.48;
    col += vec3f(1.0)*glow(side-vec2f(0.935,0.095),vec2f(0.009,0.043))*0.85;
    let fresnel = pow(1.0-z,2.2);
    let bevel = 0.55+0.45*cos(3.0*theta-0.83);
    col += mix(light,vec3f(1.0),0.36)*(fresnel*0.92+line(r-0.98,max(0.005,px))*bevel*0.68);
    let glint = max(0.0,cos(theta+2.4*t));
    col += search*(light+vec3f(0.5))*pow(glint,13.0)*(line(r-0.91,0.016)+0.4*line(r-0.91,0.092));
    let rgb = mix(haze,min(col,vec3f(1.0)),coverage);
    return vec4f(rgb,mix(halo,1.0,coverage)) * orb.deep.w;
}
