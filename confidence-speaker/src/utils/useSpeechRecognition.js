import { useState, useEffect, useRef, useCallback } from "react";
import { BACKEND_URL } from "../config";

export function useSpeechRecognition(enabled = true, sessionId = "default-session") {
  const [transcript] = useState("");
  const transcriptRef = useRef(""); 
  
  const wsRef = useRef(null);
  const audioCtxRef = useRef(null);
  const processorRef = useRef(null);
  const [liveScore, setLiveScore] = useState(null);
  const [liveVad, setLiveVad] = useState({ speech_present: false, status: "listening" });

  useEffect(() => {
    if (!enabled) {
      if (processorRef.current) {
        processorRef.current.disconnect();
      }
      if (audioCtxRef.current) {
        audioCtxRef.current.close();
      }
      return;
    }

    const startStreaming = async () => {
      try {
        const wsUrl = BACKEND_URL.replace(/^http/, "ws") + `/ws/stream/${sessionId}`;
        wsRef.current = new WebSocket(wsUrl);
        
        wsRef.current.onmessage = (event) => {
          try {
            const data = JSON.parse(event.data);
            if (data.type === "live_vad") {
              setLiveVad({
                speech_present: data.speech_present,
                status: data.status
              });
            }
            if (data.communication_score !== undefined) {
              setLiveScore(data.communication_score);
            } else if (data.confidence_score !== undefined) {
              setLiveScore(data.confidence_score);
            }
          } catch (error) {
            console.error(error);
          }
        };

        const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
        const AudioContext = window.AudioContext || window.webkitAudioContext;
        const audioContext = new AudioContext({ sampleRate: 16000 });
        audioCtxRef.current = audioContext;

        const source = audioContext.createMediaStreamSource(stream);
        const processor = audioContext.createScriptProcessor(4096, 1, 1);
        processorRef.current = processor;

        processor.onaudioprocess = (e) => {
          if (wsRef.current?.readyState === WebSocket.OPEN) {
            const inputData = e.inputBuffer.getChannelData(0);
            wsRef.current.send(inputData.buffer);
          }
        };

        source.connect(processor);
        processor.connect(audioContext.destination);
        
        console.log("🎤 Streaming RAW PCM Float32 STARTED (16kHz)");
      } catch (err) {
        console.error("🎤 Failed to access microphone:", err);
      }
    };

    startStreaming();

    return () => {
      if (processorRef.current) {
        processorRef.current.disconnect();
      }
      if (audioCtxRef.current) {
        audioCtxRef.current.close();
      }
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.close();
      }
    };
  }, [enabled, sessionId]);

  const finishSession = useCallback(async (config = {}) => {
    return new Promise((resolve) => {
      if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) {
          resolve({ valid: false, communication_score: null, status: "socket_closed" });
          return;
      }
      
      wsRef.current.onmessage = (event) => {
          try {
              const data = JSON.parse(event.data);
              resolve(data);
          } catch {
              resolve({ valid: false, communication_score: null, status: "parse_error" });
          }
      };

      wsRef.current.onclose = () => resolve({ valid: false, communication_score: null, status: "closed" });
      wsRef.current.onerror = () => resolve({ valid: false, communication_score: null, status: "error" });

      setTimeout(() => resolve({ valid: false, communication_score: null, status: "timeout" }), 35000);

      console.log("Transmission Complete. Sending Inference Trigger with context...");
      wsRef.current.send(JSON.stringify({ 
        action: "finish",
        user_id: config?.user_id || "anonymous",
        is_onboarding: config?.is_onboarding || false
      }));
    });
  }, []);

  const sendVisionTensors = useCallback((tensorArray) => {
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify({
          type: "tensor",
          data: tensorArray
      }));
    }
  }, []);

  return { transcript, transcriptRef, finishSession, liveScore, liveVad, sendVisionTensors };
}
