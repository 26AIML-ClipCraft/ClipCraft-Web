import type { EditorHighlightSegment, SegmentEditSetting } from '@/types/app';

/** 브라우저가 소리를 낼 수 있는 범위 안에서 재생한다(내보내기의 상한 8배속과 같다) */
const MIN_RATE = 0.25;
const MAX_RATE = 8;

/**
 * 원본 영상의 time(초) 위치를 미리보기에서 어떻게 틀지 정한다. 내보낸 결과처럼 구간에 정한 배속과 음소거를 적용하고,
 * 구간 밖은 원래 속도로 튼다. 구간이 겹치면 선택한 구간을 우선한다.
 */
export function getPreviewPlayback(
  time: number,
  segments: EditorHighlightSegment[],
  settings: SegmentEditSetting[],
  activeSegmentId?: number | null,
): { rate: number; muted: boolean } {
  const covering = segments.filter((segment) => time >= segment.start && time < segment.end);
  const segment = covering.find((item) => item.id === activeSegmentId) ?? covering[0];
  const setting = segment ? settings.find((item) => item.segmentId === segment.id) : undefined;
  const speed = setting && setting.speed > 0 ? setting.speed : 1;

  return { rate: Math.min(MAX_RATE, Math.max(MIN_RATE, speed)), muted: setting?.muted ?? false };
}
