// Shared shader pieces: glowing point lights and a sky colour function.
import * as THREE from 'three';

// Points drawn as soft glowing dots whose size is given in metres, with a minimum on screen so
// distant lights still sparkle. attributes: position, color, size, blink (0 = steady, >0 = phase)
export function lightPoints(U, { gain = 'uNight', minPx = 1.6, maxPx = 48, depthTest = true, blinkRate = 0.75 } = {}) {
  return new THREE.ShaderMaterial({
    uniforms: {
      uScale: U.uScale,
      uTime: U.uTime,
      uGain: U[gain] || { value: 1 },
      uFog: U.uFogDensity,
      uMinPx: { value: minPx },
      uMaxPx: { value: maxPx },
      uRate: { value: blinkRate },
    },
    vertexShader: /* glsl */ `
      attribute vec3 color;
      attribute float size;
      attribute float blink;
      uniform float uScale, uTime, uGain, uMinPx, uMaxPx, uFog, uRate;
      varying vec3 vC;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        float dist = -mv.z;
        float px = size * uScale / max(dist, 1.0);
        float a = uGain;
        if (blink > 0.0) a *= smoothstep(0.35, 0.5, fract(uTime * uRate + blink)) * (1.0 - smoothstep(0.62, 0.75, fract(uTime * uRate + blink)));
        if (blink < 0.0) a *= 0.55 + 0.45 * sin(uTime * 7.0 + blink * 13.0);
        a *= clamp(px / uMinPx, 0.25, 1.0);
        float fogf = exp(-uFog * uFog * dist * dist * 0.55);
        vC = color * a * fogf;
        gl_PointSize = clamp(px, uMinPx, uMaxPx);
        if (a <= 0.001 || size <= 0.0) gl_PointSize = 0.0;
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */ `
      varying vec3 vC;
      void main() {
        vec2 c = gl_PointCoord * 2.0 - 1.0;
        float d = dot(c, c);
        if (d > 1.0) discard;
        float g = exp(-d * 3.2) + 0.35 * exp(-d * 18.0);
        gl_FragColor = vec4(vC * g, 1.0);
      }`,
    blending: THREE.AdditiveBlending,
    transparent: true,
    depthWrite: false,
    depthTest,
  });
}

// Build a Points object from arrays.
export function pointCloud(positions, colors, sizes, blinks, material) {
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  g.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  g.setAttribute('size', new THREE.BufferAttribute(sizes, 1));
  g.setAttribute('blink', new THREE.BufferAttribute(blinks || new Float32Array(sizes.length), 1));
  g.computeBoundingSphere();
  const p = new THREE.Points(g, material);
  p.frustumCulled = false;
  return p;
}

// Sky gradient shared by the sky dome and water reflections.
export const SKY_GLSL = /* glsl */ `
uniform vec3 uSunDir;
uniform vec3 uMoonDir;
uniform vec3 uZenith;
uniform vec3 uHorizon;
uniform vec3 uGlow;
uniform vec3 uCityGlow;
uniform float uSunVis;
vec3 skyColor(vec3 d) {
  float h = d.y;
  float up = clamp(h, 0.0, 1.0);
  vec3 col = mix(uHorizon, uZenith, pow(up, 0.45));
  float s = max(dot(d, uSunDir), 0.0);
  float near = pow(s, 6.0) * (1.0 - up) ;
  col += uGlow * (near * 0.9 + pow(s, 32.0) * 0.6);
  col += uCityGlow * pow(1.0 - up, 6.0);
  if (h < 0.0) col = mix(col, uHorizon * 0.6 + uCityGlow * 0.4, clamp(-h * 6.0, 0.0, 1.0));
  return col;
}`;
