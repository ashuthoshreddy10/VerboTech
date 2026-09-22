/**
 * The vision wire format: 52 blendshape coefficients plus head pose.
 *
 * This replaces the previous payload, which was
 * `landmarks.map(p => [p.x,p.y,p.z]).flat().slice(0, 52)` - the first 17 of
 * 478 landmarks, discarding the mouth, brows and irises, and in raw image
 * coordinates so that leaning toward the camera rescaled every value. Rigid
 * head motion dominated the signal, which is why the only thing the backend
 * could extract from it was a jitter proxy.
 *
 * Blendshapes are solved from the pose-aligned canonical mesh, so they are
 * invariant to head rotation, translation and camera distance, and each one
 * is a named, FACS-adjacent quantity (`jawOpen`, `cheekSquintLeft`) rather
 * than an anonymous coordinate.
 *
 * MediaPipe's own output happens to be exactly 52 categories, which is where
 * `TemporalConvNet(num_features=52)` in the backend came from: the model was
 * written for blendshapes and wired to sliced coordinates by mistake.
 *
 * The order below is fixed by this file rather than inherited from
 * MediaPipe's output order, so a future version of the task bundle reordering
 * its categories cannot silently permute the feature vector. The backend
 * holds the identical list in `ml/vision/blendshapes.py` - the two must be
 * changed together.
 */

export const BLENDSHAPE_ORDER = [
  "_neutral",
  "browDownLeft",
  "browDownRight",
  "browInnerUp",
  "browOuterUpLeft",
  "browOuterUpRight",
  "cheekPuff",
  "cheekSquintLeft",
  "cheekSquintRight",
  "eyeBlinkLeft",
  "eyeBlinkRight",
  "eyeLookDownLeft",
  "eyeLookDownRight",
  "eyeLookInLeft",
  "eyeLookInRight",
  "eyeLookOutLeft",
  "eyeLookOutRight",
  "eyeLookUpLeft",
  "eyeLookUpRight",
  "eyeSquintLeft",
  "eyeSquintRight",
  "eyeWideLeft",
  "eyeWideRight",
  "jawForward",
  "jawLeft",
  "jawOpen",
  "jawRight",
  "mouthClose",
  "mouthDimpleLeft",
  "mouthDimpleRight",
  "mouthFrownLeft",
  "mouthFrownRight",
  "mouthFunnel",
  "mouthLeft",
  "mouthLowerDownLeft",
  "mouthLowerDownRight",
  "mouthPressLeft",
  "mouthPressRight",
  "mouthPucker",
  "mouthRight",
  "mouthRollLower",
  "mouthRollUpper",
  "mouthShrugLower",
  "mouthShrugUpper",
  "mouthSmileLeft",
  "mouthSmileRight",
  "mouthStretchLeft",
  "mouthStretchRight",
  "mouthUpperUpLeft",
  "mouthUpperUpRight",
  "noseSneerLeft",
  "noseSneerRight",
];

/** 52 coefficients + yaw + pitch + roll. */
export const VISION_FRAME_FLOATS = BLENDSHAPE_ORDER.length + 3;

/** Landmark frames are sampled at this rate; the backend derives per-minute
 *  rates (blinks, brow raises) from it, so the two must agree. */
export const VISION_FRAME_HZ = 15;

/**
 * Head orientation in degrees from MediaPipe's 4x4 facial transformation
 * matrix, which arrives as 16 floats in column-major order.
 *
 * This replaces inferring yaw from the nose's horizontal position, which
 * could not tell a turned head from a person sitting off-centre.
 */
export function eulerFromMatrix(data) {
  if (!data || data.length < 16) return { yaw: 0, pitch: 0, roll: 0 };

  // Column-major: element (row, col) lives at data[col * 4 + row].
  const m = (row, col) => data[col * 4 + row];

  const sy = Math.hypot(m(0, 0), m(1, 0));
  const degrees = 180 / Math.PI;

  // Gimbal-lock guard: near sy == 0 the yaw and roll axes coincide, so roll
  // is pinned to zero and the remaining rotation attributed to pitch.
  if (sy < 1e-6) {
    return {
      yaw: Math.atan2(-m(2, 0), sy) * degrees,
      pitch: Math.atan2(-m(1, 2), m(1, 1)) * degrees,
      roll: 0,
    };
  }

  return {
    pitch: Math.atan2(m(2, 1), m(2, 2)) * degrees,
    yaw: Math.atan2(-m(2, 0), sy) * degrees,
    roll: Math.atan2(m(1, 0), m(0, 0)) * degrees,
  };
}

/**
 * Build one wire frame. Blendshapes are looked up by name, so a coefficient
 * MediaPipe omits becomes 0 rather than shifting every later value.
 */
export function buildVisionFrame(categories, matrixData) {
  const byName = new Map();
  for (const c of categories || []) {
    byName.set(c.categoryName, c.score);
  }

  const frame = BLENDSHAPE_ORDER.map((name) => byName.get(name) ?? 0);
  const { yaw, pitch, roll } = eulerFromMatrix(matrixData);
  frame.push(yaw, pitch, roll);
  return frame;
}
