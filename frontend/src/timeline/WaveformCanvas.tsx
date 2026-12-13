import React, { useEffect, useRef, useState } from 'react';
import type { TranscriptSegmentResponse } from '../types/api';

interface WaveformCanvasProps {
  mediaUrl: string | null;
  durationSec: number;
  currentTime: number;
  zoom: number;
  segments: TranscriptSegmentResponse[];
  onSeek: (timeSec: number) => void;
}

export const WaveformCanvas: React.FC<WaveformCanvasProps> = ({
  mediaUrl,
  durationSec,
  currentTime,
  zoom,
  segments,
  onSeek,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const [peaks, setPeaks] = useState<number[]>([]);
  const [decodedFromAudio, setDecodedFromAudio] = useState(false);

  // Decode actual Web Audio API waveform peaks when mediaUrl is available
  useEffect(() => {
    let cancelled = false;
    if (!mediaUrl) {
      setDecodedFromAudio(false);
      setPeaks([]);
      return;
    }

    void (async () => {
      try {
        const res = await fetch(mediaUrl);
        const buf = await res.arrayBuffer();
        const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
        const ctx = new AudioCtx();
        const audioBuffer = await ctx.decodeAudioData(buf);
        const channelData = audioBuffer.getChannelData(0);
        const barCount = 320;
        const step = Math.max(1, Math.floor(channelData.length / barCount));
        const nextPeaks: number[] = [];
        for (let i = 0; i < barCount; i++) {
          let max = 0;
          const start = i * step;
          const end = Math.min(channelData.length, start + step);
          for (let j = start; j < end; j++) {
            const amp = Math.abs(channelData[j]);
            if (amp > max) max = amp;
          }
          nextPeaks.push(Math.min(1, max));
        }
        await ctx.close();
        if (!cancelled) {
          setPeaks(nextPeaks);
          setDecodedFromAudio(true);
        }
      } catch {
        if (!cancelled) {
          setDecodedFromAudio(false);
          setPeaks([]);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [mediaUrl]);

  // Draw waveform + segment regions + playhead
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    canvas.width = width * dpr;
    canvas.height = height * dpr;
    ctx.scale(dpr, dpr);

    // Background
    ctx.fillStyle = '#090B10';
    ctx.fillRect(0, 0, width, height);

    // Center line
    ctx.strokeStyle = '#1E2536';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(0, height / 2);
    ctx.lineTo(width, height / 2);
    ctx.stroke();

    const safeDuration = Math.max(0.5, durationSec);
    const barCount = decodedFromAudio && peaks.length > 0 ? peaks.length : 240;
    const barWidth = width / barCount;

    for (let i = 0; i < barCount; i++) {
      const t = (i / barCount) * safeDuration;
      let amp = 0.08;
      if (decodedFromAudio && peaks.length > 0) {
        amp = Math.max(0.06, peaks[i]);
      } else {
        // Activity envelope strictly tied to real segment / word activity intervals
        const inSeg = segments.find((s) => t >= s.start_sec && t <= s.end_sec);
        if (inSeg) {
          const activeWord = inSeg.words.find((w) => t >= w.start_sec && t <= w.end_sec);
          const wave = Math.abs(Math.sin(i * 0.45) * 0.4 + Math.cos(i * 0.17) * 0.25);
          amp = activeWord ? Math.max(0.28, Math.min(0.95, 0.35 + wave)) : 0.16;
        }
      }

      const barHeight = amp * (height - 16);
      const x = i * barWidth;
      const y = (height - barHeight) / 2;
      const isPlayed = t <= currentTime;
      ctx.fillStyle = isPlayed ? '#38BDF8' : '#334155';
      ctx.fillRect(x, y, Math.max(1.5, barWidth - 1), barHeight);
    }

    // Playhead
    const playX = Math.max(0, Math.min(width, (currentTime / safeDuration) * width));
    ctx.strokeStyle = '#F59E0B';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(playX, 0);
    ctx.lineTo(playX, height);
    ctx.stroke();
  }, [peaks, decodedFromAudio, durationSec, currentTime, segments, zoom]);

  const handlePointerSeek = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
    onSeek(ratio * Math.max(0.5, durationSec));
  };

  return (
    <div className="relative">
      <canvas
        ref={canvasRef}
        onClick={handlePointerSeek}
        className="h-24 w-full cursor-crosshair rounded-lg border border-[#232A3B]"
      />
      <div className="mt-1 flex items-center justify-between text-[10px] font-mono text-slate-500">
        <span>
          {decodedFromAudio
            ? 'Decoded Web Audio waveform peaks'
            : 'Speech activity envelope (segment/word bounds)'}
        </span>
        <span>Click anywhere on waveform to scrub playhead</span>
      </div>
    </div>
  );
};
