import { useEffect, useRef, useState } from "react";

import {
  VISION_FRAME_HZ,
  buildVisionFrame,
  eulerFromMatrix,
} from "./blendshapes";

export function useFaceAnalyzer(enabled, onTensors, speechPresent = false) {
  const videoRef = useRef(null);
  const landmarkerRef = useRef(null);
  const rafRef = useRef(null);
  const windowRef = useRef([]); // 1-second sliding window (~30 frames)
  const speechPresentRef = useRef(speechPresent);

  useEffect(() => {
    speechPresentRef.current = speechPresent;
  }, [speechPresent]);

  // 🔒 Last emitted values
  const lastMetricsRef = useRef({
    eyeContact: "Off",
    expressiveness: "Off",
  });

  const [faceMetrics, setFaceMetrics] = useState({
    eyeContact: "Off",
    expressiveness: "Off",
  });

  const [problem, setProblem] = useState(null);

  useEffect(() => {
    if (!enabled) {
      lastMetricsRef.current = {
        eyeContact: "Disabled",
        expressiveness: "Disabled",
      };
      setFaceMetrics({
        eyeContact: "Disabled",
        expressiveness: "Disabled",
      });
      return;
    }

    let stream;
    let cancelled = false;
    let retryTimer = null;

    async function init() {
      try {
        if (cancelled) return;

        if (!videoRef.current) {
          // The <video> element mounts in the same commit as this effect, so a
          // short retry is expected. The handle is tracked so an unmount during
          // the wait does not leave a timer (and a camera request) behind.
          retryTimer = setTimeout(init, 100);
          return;
        }

        const video = videoRef.current;

        stream = await navigator.mediaDevices.getUserMedia({ video: true });
        if (cancelled) {
          // StrictMode's double-invoked effect can cancel while this await is
          // pending; release the camera rather than leaving the light on.
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        video.srcObject = stream;
        video.muted = true;
        video.playsInline = true;

        try {
          await video.play();
        } catch {
          // ignore race condition
        }

        const vision = await import("@mediapipe/tasks-vision");
        const { FilesetResolver, FaceLandmarker } = vision;

        const resolver = await FilesetResolver.forVisionTasks(
          "https://cdn.jsdelivr.net/npm/@mediapipe/tasks-vision@0.10.0/wasm"
        );

        landmarkerRef.current =
          await FaceLandmarker.createFromOptions(resolver, {
            baseOptions: {
              // The `mediapipe-assets` bucket (previously used here) hosts a
              // landmarks-only bundle with no blendshape classification head -
              // 1.4 MB, versus 3.76 MB for this one. Asking it for blendshapes
              // failed graph initialisation outright ("$BLENDSHAPES Tag and
              // blendshapes model must be both set... blendshapes model is
              // set: false"), so face analysis never started at all. This is
              // MediaPipe's own published bundle, which includes the head.
              modelAssetPath:
                "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/latest/face_landmarker.task",
            },
            runningMode: "VIDEO",
            numFaces: 1,
            // The two outputs this analyser is actually built on. Without
            // them the only signal available is raw landmark coordinates,
            // which move with the head and the camera rather than with the
            // expression.
            outputFaceBlendshapes: true,
            outputFacialTransformationMatrixes: true,
          });

        const analyze = () => {
          if (cancelled || !landmarkerRef.current) return;

          try {
            const now = performance.now();
            const result = landmarkerRef.current.detectForVideo(video, now);

            if (!result.faceLandmarks || result.faceLandmarks.length === 0) {
              // Face not detected
              if (lastMetricsRef.current.eyeContact !== "Off-Camera") {
                lastMetricsRef.current = {
                  eyeContact: "Off-Camera",
                  expressiveness: "Flat"
                };
                setFaceMetrics({ eyeContact: "Off-Camera", expressiveness: "Flat" });
              }
            } else {
              const lm = result.faceLandmarks[0];
              const blendshapes = result.faceBlendshapes?.[0]?.categories || [];
              const matrixData = result.facialTransformationMatrixes?.[0]?.data;

              if (lm[1] && lm[13] && lm[14]) {
                // Real head orientation, rather than inferring yaw from where
                // the nose sits horizontally - that could not distinguish a
                // turned head from someone seated off-centre.
                const { yaw, pitch } = eulerFromMatrix(matrixData);

                // Iris gaze vector check (if iris landmarks available)
                let irisAligned = true;
                if (lm[468] && lm[473]) {
                  const leftEyeCenter = (lm[33].x + lm[133].x) / 2.0;
                  const rightEyeCenter = (lm[362].x + lm[263].x) / 2.0;
                  const irisOffsetLeft = Math.abs(lm[468].x - leftEyeCenter);
                  const irisOffsetRight = Math.abs(lm[473].x - rightEyeCenter);
                  if (irisOffsetLeft > 0.04 || irisOffsetRight > 0.04) {
                    irisAligned = false;
                  }
                }

                // Instant frame status
                let frameGaze = "Good";
                if (Math.abs(yaw) > 25 || Math.abs(pitch) > 22) {
                  frameGaze = "Off-Camera";
                } else if (!irisAligned || Math.abs(yaw) > 12 || Math.abs(pitch) > 12) {
                  frameGaze = "Low Alignment";
                }

                // Add to 1-second sliding window (~30 frames)
                windowRef.current.push(frameGaze);
                if (windowRef.current.length > 30) {
                  windowRef.current.shift();
                }

                // Window consensus voting
                const goodCount = windowRef.current.filter(g => g === "Good").length;
                const offCount = windowRef.current.filter(g => g === "Off-Camera").length;
                
                let eyeContact = "Good";
                if (offCount > windowRef.current.length * 0.4) {
                  eyeContact = "Off-Camera";
                } else if (goodCount < windowRef.current.length * 0.5) {
                  eyeContact = "Low Alignment";
                }

                // Expressiveness from named blendshape activations rather
                // than raw landmark y-deltas, which scaled with the distance
                // from the camera: the same expression read as "Flat" when
                // sitting back and "Expressive" when leaning in.
                const shape = (name) =>
                  blendshapes.find((c) => c.categoryName === name)?.score ?? 0;

                const jawOpen = shape("jawOpen");
                const smile = Math.max(shape("mouthSmileLeft"), shape("mouthSmileRight"));
                const brow = Math.max(
                  shape("browInnerUp"),
                  shape("browOuterUpLeft"),
                  shape("browOuterUpRight")
                );
                const activation = Math.max(jawOpen, smile, brow);

                let expressiveness = "Flat";
                if (!speechPresentRef.current) {
                  expressiveness = activation > 0.15 ? "Facial Activity (Silent)" : "Flat";
                } else {
                  expressiveness = activation > 0.12 ? "Expressive Communication" : "Flat";
                }

                const last = lastMetricsRef.current;
                if (
                  last.eyeContact !== eyeContact ||
                  last.expressiveness !== expressiveness
                ) {
                  lastMetricsRef.current = { eyeContact, expressiveness };
                  setFaceMetrics({ eyeContact, expressiveness });
                }

                // Stream the blendshape frame to the backend. 15 Hz rather
                // than the previous 10: a blink lasts 100-400 ms, so a 100 ms
                // sampling interval missed a meaningful share of them. The
                // backend derives per-minute rates from VISION_FRAME_HZ, so
                // the two constants have to move together.
                if (onTensors && blendshapes.length > 0) {
                  if (!landmarkerRef.current.lastSendTime) landmarkerRef.current.lastSendTime = 0;
                  if (now - landmarkerRef.current.lastSendTime > 1000 / VISION_FRAME_HZ) {
                    onTensors(buildVisionFrame(blendshapes, matrixData));
                    landmarkerRef.current.lastSendTime = now;
                  }
                }
              }
            }
          } catch {
            // swallow occasional MediaPipe frame errors
          }

          rafRef.current = requestAnimationFrame(analyze);
        };

        analyze();
      } catch (e) {
        if (cancelled) return;
        console.error("Face analyzer failed:", e);
        // The voice is recorded separately and does not need any of this.
        setProblem(
          stream
            ? "Camera analysis could not start. Your voice is still being recorded and scored."
            : e?.name === "NotAllowedError"
              ? "The camera is blocked. Your voice is still being recorded and scored."
              : "No camera could be used. Your voice is still being recorded and scored."
        );
      }
    }

    init();

    const videoEl = videoRef.current;

    return () => {
      cancelled = true;
      clearTimeout(retryTimer);
      cancelAnimationFrame(rafRef.current);
      if (videoEl) videoEl.srcObject = null;
      if (stream) stream.getTracks().forEach((t) => t.stop());
      // The WASM landmarker holds a GPU/WASM context that is not reclaimed by
      // GC alone; releasing it prevents a leak across repeated sessions.
      if (landmarkerRef.current) {
        try {
          landmarkerRef.current.close?.();
        } catch {
          /* already disposed */
        }
        landmarkerRef.current = null;
      }
      windowRef.current = [];
    };
  }, [enabled, onTensors]);

  return {
    ...faceMetrics,
    videoRef,
    problem: enabled ? problem : null,
  };
}
