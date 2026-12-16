import { downloadExportedVideo, exportFileName, requestExportVideo } from '@/api/export';
import { toExportAspect, type AspectSetting } from '@/lib/aspect';
import { mapCuesToTimeline, type SubtitleStyle } from '@/lib/subtitles';
import type { EditorHighlightSegment, SegmentEditSetting, SubtitleCue } from '@/types/app';

export interface EditedVideo {
  videoPath: string;
  segments: EditorHighlightSegment[];
  segmentEditSettings: SegmentEditSetting[];
  /** 지금 보이는(내보내기 대상) 자막 */
  subtitles: SubtitleCue[];
  subtitleStyle: SubtitleStyle;
  includeSubtitles: boolean;
  /** 내보낼 화면 비율. 없거나 'source'면 원본 비율 그대로 */
  aspect?: AspectSetting;
  /** 내려받는 파일 이름에 쓴다 */
  title?: string | null;
}

/** 편집한 내용으로 영상을 만들어 내려받는다(편집 화면과 프로젝트 목록이 함께 쓴다). 만든 영상의 길이(초)를 돌려준다. */
export async function exportEditedVideo(
  { videoPath, segments, segmentEditSettings, subtitles, subtitleStyle, includeSubtitles, aspect = 'source', title }: EditedVideo,
  onProgress?: (percent: number) => void,
): Promise<number> {
  const cues = includeSubtitles ? mapCuesToTimeline(subtitles, segments, segmentEditSettings, subtitleStyle.bilingual, subtitleStyle.showExtra) : [];
  const blob = await requestExportVideo(videoPath, segments, segmentEditSettings, cues.length > 0 ? { cues, style: subtitleStyle } : undefined, toExportAspect(aspect), onProgress);
  downloadExportedVideo(blob, exportFileName(title));

  const seconds = segments.reduce((total, segment) => total + Math.max(0, segment.end - segment.start) / (segmentEditSettings.find((item) => item.segmentId === segment.id)?.speed || 1), 0);
  return Math.round(seconds * 10) / 10;
}
