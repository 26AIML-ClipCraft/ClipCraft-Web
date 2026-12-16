import { useRef, useState } from 'react';
import Icon from '@/components/Icon';
import { icons } from '@/components/icons';
import { formatClock } from '@/lib/highlights';

interface TouchVideoPlayerProps {
  accent: string;
  poster?: string;
  src: string;
}

type FullscreenVideo = HTMLVideoElement & { webkitEnterFullscreen?: () => void };

/**
 * 휴대폰용 미리보기. 기본 재생 컨트롤은 화면 가운데를 크게 덮어서 장면이 잘 안 보이므로,
 * 조작 버튼과 탐색 막대를 아래쪽 한 줄에만 둔다. 영상을 누르면 재생·일시정지한다.
 */
export default function TouchVideoPlayer({ accent, poster, src }: TouchVideoPlayerProps) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);

  const togglePlay = () => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) video.play().catch(() => undefined);
    else video.pause();
  };

  const seek = (next: number) => {
    const video = videoRef.current;
    if (!video) return;
    video.currentTime = next;
    setTime(next);
  };

  const enterFullscreen = () => {
    const video = videoRef.current as FullscreenVideo | null;
    if (!video) return;
    if (video.requestFullscreen) video.requestFullscreen().catch(() => undefined);
    else video.webkitEnterFullscreen?.();
  };

  return (
    <div className="flex h-full w-full flex-col">
      <video
        ref={videoRef}
        className="min-h-0 w-full flex-1 object-contain"
        src={src}
        poster={poster}
        playsInline
        preload="metadata"
        onClick={togglePlay}
        onLoadedMetadata={(event) => setDuration(event.currentTarget.duration || 0)}
        onTimeUpdate={(event) => setTime(event.currentTarget.currentTime)}
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
      />
      <div className="flex shrink-0 items-center gap-2 px-2 py-1.5">
        <button type="button" aria-label={playing ? '일시정지' : '재생'} onClick={togglePlay} className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full border-0 bg-transparent">
          <Icon d={playing ? icons.pause : icons.play} size={15} stroke="#fff" fill="#fff" />
        </button>
        <input
          type="range"
          aria-label="영상 위치"
          className="h-9 min-w-0 flex-1"
          style={{ accentColor: accent }}
          min={0}
          max={duration || 0}
          step={0.1}
          value={Math.min(time, duration || 0)}
          onChange={(event) => seek(Number(event.target.value))}
        />
        <span className="shrink-0 font-mono text-[10.5px] text-white/80">
          {formatClock(time)} / {formatClock(duration)}
        </span>
        <button type="button" aria-label="전체 화면" onClick={enterFullscreen} className="flex h-9 w-8 shrink-0 items-center justify-center border-0 bg-transparent">
          <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M8 3H3v5M16 3h5v5M8 21H3v-5M16 21h5v-5" />
          </svg>
        </button>
      </div>
    </div>
  );
}
