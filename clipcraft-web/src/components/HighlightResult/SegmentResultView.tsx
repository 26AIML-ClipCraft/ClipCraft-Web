import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useTheme } from '@/App';
import FullLengthTimeline from '@/components/HighlightResult/FullLengthTimeline';
import HighlightRow from '@/components/HighlightResult/HighlightRow';
import Icon from '@/components/Icon';
import Logo from '@/components/Logo';
import MonoLabel from '@/components/MonoLabel';
import PillButton from '@/components/PillButton';
import { icons } from '@/components/icons';
import { formatClock, totalDuration } from '@/lib/highlights';
import { captureVideoThumbnail } from '@/lib/videoUpload';
import { useProjectFrames } from '@/lib/useProjectFrames';
import type { HighlightCandidate } from '@/types/app';

export interface SegmentResultItem extends HighlightCandidate {
  /** 구간 아래에 덧붙이는 설명(추천 이유 등) */
  note?: string;
}

interface SegmentResultViewProps {
  items: SegmentResultItem[];
  /** 영상 전체 길이(초)와 오디오 파형 */
  duration: number;
  amplitudes: number[];
  videoUrl: string;
  /** 서버에 저장된 프로젝트의 영상이면, 구간 미리보기를 서버가 뽑아 준다. */
  projectId?: string;
  text: {
    eyebrow: string;
    title: string;
    description: string;
    listLabel: string;
    hint: string;
    needSelection: string;
    retry: string;
    emptyTitle: string;
    emptyDescription: string;
  };
  retryIcon: 'zap' | 'wand';
  /** 화면별로 구분하는 data-testid */
  ids: Record<'root' | 'back' | 'title' | 'play' | 'list' | 'row' | 'check' | 'actionbar' | 'summary' | 'retry' | 'confirm', string>;
  backLabel: string;
  confirmLabel: string;
  saving?: boolean;
  onBack: () => void;
  onRetry: () => void;
  /** 고른 구간을 목록 순서대로 넘긴다 */
  onConfirm: (selected: SegmentResultItem[]) => void;
}

/** 찾은 구간을 고르는 화면(하이라이트 추출·시나리오 추천 공용): 왼쪽은 영상과 전체 타임라인, 오른쪽은 구간 목록 */
export default function SegmentResultView({ items, duration, amplitudes, videoUrl, projectId, text, retryIcon, ids, backLabel, confirmLabel, saving = false, onBack, onRetry, onConfirm }: SegmentResultViewProps) {
  const { accent } = useTheme();

  const [selected, setSelected] = useState<Set<number>>(() => new Set(items.map((item) => item.id)));
  const [activeId, setActiveId] = useState<number | null>(items[0]?.id ?? null);
  const [position, setPosition] = useState(items[0]?.start ?? 0);
  const [playing, setPlaying] = useState(false);
  const [thumbnails, setThumbnails] = useState<Record<number, string>>({});
  const videoRef = useRef<HTMLVideoElement>(null);
  const { frameUrl, ready: framesReady } = useProjectFrames(projectId);

  const active = useMemo(() => items.find((item) => item.id === activeId) ?? null, [items, activeId]);
  const selectedItems = useMemo(() => items.filter((item) => selected.has(item.id)), [items, selected]);
  const selectedTotal = totalDuration(selectedItems);

  // 서버가 썸네일을 주지 않은 구간은 올린 영상에서 가운데 프레임을 직접 캡처한다.
  useEffect(() => {
    let cancelled = false;
    const pending = items.filter((item) => !item.thumbnail);
    if (projectId && !framesReady) return;
    if (frameUrl) {
      setThumbnails(Object.fromEntries(pending.map((item) => [item.id, frameUrl((item.start + item.end) / 2)])));
      return;
    }
    (async () => {
      for (const item of pending) {
        try {
          const frame = await captureVideoThumbnail(videoUrl, duration, (item.start + item.end) / 2);
          if (cancelled) return;
          setThumbnails((current) => ({ ...current, [item.id]: frame }));
        } catch {
          // 썸네일이 없어도 목록은 쓸 수 있다.
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [items, videoUrl, duration, projectId, frameUrl, framesReady]);

  const seekTo = useCallback((seconds: number) => {
    const video = videoRef.current;
    if (video) video.currentTime = seconds;
    setPosition(seconds);
  }, []);

  const pause = useCallback(() => {
    videoRef.current?.pause();
    setPlaying(false);
  }, []);

  const focusHighlight = (item: HighlightCandidate) => {
    setActiveId(item.id);
    pause();
    seekTo(item.start);
  };

  const seekOnTimeline = (seconds: number) => {
    pause();
    seekTo(seconds);
    const hit = items.find((item) => seconds >= item.start && seconds <= item.end);
    if (hit) setActiveId(hit.id);
  };

  const togglePlay = () => {
    const video = videoRef.current;
    if (!video || !active) return;
    if (playing) {
      pause();
      return;
    }
    if (position < active.start || position >= active.end) seekTo(active.start);
    void video.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
  };

  // 활성 구간 안에서만 재생하고, 끝에 닿으면 멈춘다.
  const handleTimeUpdate = () => {
    const video = videoRef.current;
    if (!video) return;
    setPosition(video.currentTime);
    if (playing && active && video.currentTime >= active.end) {
      video.pause();
      setPlaying(false);
      setPosition(active.end);
    }
  };

  const toggleSelected = (id: number) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const header = (
    <div className="mb-8 flex w-full max-w-[960px] items-center justify-between">
      <button
        type="button"
        onClick={onBack}
        data-testid={ids.back}
        className="inline-flex cursor-pointer items-center gap-[7px] rounded-full border border-line-soft bg-glass py-1.5 pr-3 pl-2.5 text-[12.5px] font-[500] tracking-[-0.1px] text-ink-72 transition-colors hover:bg-glass-hover"
      >
        <Icon d={icons.arrowL} size={13} strokeWidth={2} />
        {backLabel}
      </button>
      <Logo height={32} />
    </div>
  );

  // 보여 줄 구간이 하나도 없는 경우
  if (items.length === 0) {
    return (
      <div data-testid={ids.root} className="flex min-h-screen flex-col items-center bg-canvas px-10 pt-[22px] pb-20 max-[760px]:px-5">
        {header}
        <div className="mt-10 flex max-w-[420px] flex-col items-center gap-4 text-center">
          <h1 className="text-[28px] font-[620] leading-[1.15] tracking-[-0.8px]">{text.emptyTitle}</h1>
          <p className="text-sm leading-[1.6] tracking-[-0.1px] text-ink-56">{text.emptyDescription}</p>
          <div className="flex gap-2.5">
            <PillButton variant="white" icon={retryIcon} small onClick={onRetry}>
              {text.retry}
            </PillButton>
            <PillButton variant="black" small onClick={onBack}>
              {backLabel}
            </PillButton>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div data-testid={ids.root} className="flex min-h-screen flex-col items-center bg-canvas px-10 pt-[22px] pb-[120px] max-[760px]:px-5">
      {header}

      <div className="mb-7 max-w-[640px] text-center">
        <MonoLabel className="mb-3.5 block">
          {text.eyebrow} · 전체 {formatClock(duration)} 분석
        </MonoLabel>
        <h1 className="mb-2.5 text-[38px] font-[620] leading-[1.1] tracking-[-1.1px] max-[760px]:text-[30px]" data-testid={ids.title}>
          {text.title}
        </h1>
        <p className="whitespace-pre-line text-sm leading-[1.6] tracking-[-0.1px] text-ink-56">{text.description}</p>
      </div>

      <div className="grid w-full max-w-[960px] grid-cols-[1.2fr_1fr] items-stretch gap-4 max-[760px]:grid-cols-1">
        {/* 왼쪽: 프리뷰 + 전체 길이 타임라인 */}
        <section className="flex flex-col gap-4 rounded-[14px] border border-line-soft bg-white p-5">
          <div className="relative aspect-video w-full overflow-hidden rounded-[10px] bg-stage">
            <video ref={videoRef} src={videoUrl} playsInline preload="metadata" onLoadedMetadata={() => active && seekTo(active.start)} onTimeUpdate={handleTimeUpdate} onEnded={() => setPlaying(false)} onClick={togglePlay} className="h-full w-full object-contain" aria-label="영상 미리보기" />
            <button
              type="button"
              aria-label={playing ? '일시정지' : '재생'}
              data-testid={ids.play}
              onClick={togglePlay}
              className="absolute top-1/2 left-1/2 flex h-[52px] w-[52px] -translate-x-1/2 -translate-y-1/2 max-[760px]:top-auto max-[760px]:left-auto max-[760px]:right-2.5 max-[760px]:bottom-2.5 max-[760px]:h-9 max-[760px]:w-9 max-[760px]:translate-x-0 max-[760px]:translate-y-0 max-[760px]:!opacity-100 cursor-pointer items-center justify-center rounded-full border-0 bg-white/90 shadow-[0_6px_20px_rgba(0,0,0,0.3)] focus-visible:outline-2 focus-visible:outline-offset-3 focus-visible:outline-dashed focus-visible:outline-white"
              style={{ opacity: playing ? 0 : 1, transition: 'opacity 0.18s' }}
              onFocus={(event) => (event.currentTarget.style.opacity = '1')}
              onBlur={(event) => (event.currentTarget.style.opacity = playing ? '0' : '1')}
            >
              <Icon d={playing ? icons.pause : icons.play} size={18} stroke="#000" fill="#000" />
            </button>
            <span className="absolute bottom-2.5 left-3 rounded-[4px] bg-black/55 px-2 py-[3px] font-mono text-[11px] text-white">
              {formatClock(position)} / {formatClock(duration)}
            </span>
            {active && (
              <span className="absolute top-2.5 right-3 inline-flex max-w-[calc(100%-24px)] items-center gap-[5px] rounded-full px-[9px] py-[3px] text-[11px] font-[540] text-white" style={{ background: accent }}>
                <Icon d={icons[retryIcon]} size={10} stroke="#fff" strokeWidth={2} />
                <span className="truncate">{active.label}</span>
              </span>
            )}
          </div>

          <FullLengthTimeline
            accent={accent}
            duration={duration}
            highlights={items}
            selected={selected}
            activeId={activeId}
            position={position}
            amplitudes={amplitudes}
            onSeek={seekOnTimeline}
            onFocusHighlight={focusHighlight}
          />
        </section>

        {/* 오른쪽: 하이라이트 구간 */}
        <section className="relative rounded-[14px] border border-line-soft bg-white max-[760px]:min-h-0 min-[761px]:min-h-[360px]">
         <div className="flex flex-col gap-3 p-5 min-[761px]:absolute min-[761px]:inset-0">
          <MonoLabel>
            {text.listLabel} · {items.length}
          </MonoLabel>
          <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-y-auto pr-1 max-[760px]:max-h-[480px]" data-testid={ids.list}>
            {items.map((item) => (
              <HighlightRow
                key={item.id}
                accent={accent}
                highlight={item}
                note={item.note}
                testIds={{ row: ids.row, check: ids.check }}
                thumbnail={item.thumbnail ?? thumbnails[item.id]}
                selected={selected.has(item.id)}
                active={activeId === item.id}
                onToggle={() => toggleSelected(item.id)}
                onFocus={() => focusHighlight(item)}
              />
            ))}
          </div>
         </div>
        </section>
      </div>

      {/* 하단 고정 액션 바 */}
      <div className="fixed inset-x-0 bottom-0 z-10 flex justify-center border-t border-line-soft bg-white/95 px-10 py-3.5 backdrop-blur-[8px] max-[760px]:px-4 max-[760px]:py-2.5" data-testid={ids.actionbar}>
        <div className="flex w-full max-w-[960px] items-center gap-3 max-[760px]:flex-wrap max-[760px]:gap-2">
          <div className="flex-1 max-[760px]:flex max-[760px]:basis-full max-[760px]:items-baseline max-[760px]:gap-2">
            <div className="text-sm font-[540] tracking-[-0.2px]" data-testid={ids.summary}>
              {selected.size}개 선택 · 총 {formatClock(selectedTotal)}
            </div>
            {/* 좁은 화면에서도 "하나 이상 선택" 안내는 숨기지 않는다. */}
            <div role="status" className={selected.size === 0 ? 'text-[11.5px] text-danger-ink' : 'text-[11.5px] text-ink-56 max-[760px]:hidden'}>
              {selected.size === 0 ? text.needSelection : text.hint}
            </div>
          </div>
          <PillButton variant="white" icon={retryIcon} small onClick={onRetry} testId={ids.retry} className="max-[760px]:flex-1 max-[760px]:justify-center">
            {text.retry}
          </PillButton>
          <PillButton
            variant="accent"
            icon="wand"
            disabled={saving || selected.size === 0}
            onClick={() => onConfirm(selectedItems)}
            testId={ids.confirm}
            className="max-[760px]:flex-[2] max-[760px]:justify-center"
          >
            {confirmLabel}
          </PillButton>
        </div>
      </div>
    </div>
  );
}
