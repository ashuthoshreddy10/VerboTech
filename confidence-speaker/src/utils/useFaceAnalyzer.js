import { useEffect, useRef, useState } from "react";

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

    async function init() {
      try {
        if (!videoRef.current) {
          setTimeout(init, 100);
          return;
        }

        const video = videoRef.current;

        stream = await navigator.mediaDevices.getUserMedia({ video: true });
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
              modelAssetPath:
                "https://storage.googleapis.com/mediapipe-assets/face_landmarker.task",
            },
            runningMode: "VIDEO",
            numFaces: 1,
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

              if (lm[1] && lm[13] && lm[14]) {
                const noseX = lm[1].x;
                const cheekLeft = lm[234] ? lm[234].x : 0.2;
                const cheekRight = lm[454] ? lm[454].x : 0.8;

                // Head pose yaw balance
                const leftDist = Math.abs(noseX - cheekLeft);
                const rightDist = Math.abs(cheekRight - noseX);
                const yawImbalance = Math.abs(leftDist - rightDist) / (leftDist + rightDist + 1e-6);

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
                if (yawImbalance > 0.35) {
                  frameGaze = "Off-Camera";
                } else if (!irisAligned || noseX < 0.40 || noseX > 0.60) {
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

                // Expressiveness Contextualization
                const mouthOpen = Math.abs(lm[13].y - lm[14].y);
                const browElev = (lm[70] && lm[300]) ? Math.abs(lm[70].y - lm[300].y) : 0.0;
                
                let expressiveness = "Flat";
                if (!speechPresentRef.current) {
                  expressiveness = (mouthOpen > 0.02 || browElev > 0.03) ? "Facial Activity (Silent)" : "Flat";
                } else {
                  expressiveness = (mouthOpen > 0.022 || browElev > 0.025) ? "Expressive Communication" : "Flat";
                }

                const last = lastMetricsRef.current;
                if (
                  last.eyeContact !== eyeContact ||
                  last.expressiveness !== expressiveness
                ) {
                  lastMetricsRef.current = { eyeContact, expressiveness };
                  setFaceMetrics({ eyeContact, expressiveness });
                }

                // Stream Tensors to backend for TCN (throttled to 10Hz)
                if (onTensors && result.faceLandmarks.length > 0) {
                  if (!landmarkerRef.current.lastSendTime) landmarkerRef.current.lastSendTime = 0;
                  if (now - landmarkerRef.current.lastSendTime > 100) {
                    const tensor = lm.map(p => [p.x, p.y, p.z]).flat().slice(0, 52);
                    while (tensor.length < 52) tensor.push(0.0);
                    onTensors(tensor);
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
        console.error("Face analyzer failed:", e);
      }
    }

    init();

    return () => {
      cancelled = true;
      cancelAnimationFrame(rafRef.current);
      if (stream) stream.getTracks().forEach((t) => t.stop());
    };
  }, [enabled, onTensors]);

  return {
    ...faceMetrics,
    videoRef,
  };
}
