import type { Dispatch, RefObject, SetStateAction } from 'react';
import type { EditorSavedState, SavedChatMessage } from '@/api/projects';
import type { IconName } from '@/components/icons';
import type { ChatMessage as AppChatMessage, EditorHighlightSegment, HighlightAnalysisData, SegmentEditSetting, SubtitleCue } from '@/types/app';

export interface EditorScreenProps {
  onBack: () => void;
  analysis?: HighlightAnalysisData;
  projectName?: string;
  videoPath?: string;
  videoUrl?: string;
  videoName?: string;
  /** 서버에 저장되는 프로젝트의 ID. 있으면 편집 내용을 자동 저장한다. */
  projectId?: string;
  jobId?: string;
  /** 프로젝트 목록 썸네일이 이미 있으면 true */
  hasPreview?: boolean;
  /** 프로젝트 영상에서 시나리오를 추천받는 / 하이라이트를 추출하는 화면으로 이동 */
  onOpenRecommend?: () => void;
  onOpenHighlights?: () => void;
  /** 프로젝트를 다시 열 때 서버에서 불러온 편집 내용 */
  initialEditor?: EditorSavedState;
}

export interface PlayerControlsProps {
  accent: string;
  dragging: boolean;
  duration: number;
  muted: boolean;
  onSeekForward: () => void;
  onToggleMute: () => void;
  playing: boolean;
  progress: number;
  scrubberRef: RefObject<HTMLDivElement | null>;
  setDragging: Dispatch<SetStateAction<boolean>>;
  setPlaying: Dispatch<SetStateAction<boolean>>;
  setProgress: Dispatch<SetStateAction<number>>;
}

export interface WaveformTimelineProps {
  accent: string;
  activeCueId?: number;
  duration: number;
  onCueAdd: (time: number) => void;
  onCueMove: (cueId: number, start: number) => void;
  onCueSelect: (cueId: number) => void;
  selectedCueId: number | null;
  onCueTimeChange: (cueId: number, edge: 'start' | 'end', time: number) => void;
  onSegmentChange: (segmentId: number, edge: 'start' | 'end', time: number) => void;
  /** 타임라인의 번호 핀을 눌렀을 때(목록 순서 기준 index) */
  onSegmentPick: (index: number) => void;
  activeSegmentId: number | null;
  /** 자막 트랙 접기/펴기 */
  subtitleTrackOpen: boolean;
  onSubtitleTrackToggle: () => void;
  progress: number;
  /** 비슷한 장면 목록을 펼친 구간의 후보들. 타임라인에 반투명 클립과 번호 핀으로 표시한다. */
  alternativeRanges?: { listIndex: number; segmentId: number; start: number; end: number }[];
  segments: EditorHighlightSegment[];
  setPlaying: Dispatch<SetStateAction<boolean>>;
  setProgress: Dispatch<SetStateAction<number>>;
  subtitleCues: SubtitleCue[];
  waveHeights: number[];
}

export interface HighlightListProps {
  activeSegment: number | null;
  /** 지금 재생 위치(초). 이 시간이 속한 구간도 선택처럼 강조한다. */
  currentTime: number;
  /** 비슷한 장면 중 하나를 고른다: 그 구간이 현재 구간이 되고, 지금 구간은 대안으로 내려간다. */
  onAlternativeSelect: (segmentId: number, alternativeIndex: number) => void;
  /** 후보 줄을 누르면 바꾸지 않고 그 후보 구간부터 재생한다. */
  onAlternativePlay: (segmentId: number, alternativeIndex: number) => void;
  /** 비슷한 장면 목록을 펼친 구간 id (없으면 null) */
  openAlternativesId: number | null;
  onOpenAlternatives: (segmentId: number | null) => void;
  /** 후보 구간의 대표 이미지. 키는 `${start.toFixed(2)}:${end.toFixed(2)}` */
  alternativeThumbnails: Record<string, string>;
  onSegmentClick: (index: number) => void;
  onSegmentDelete: (segmentId: number) => void;
  onSegmentsReorder: (fromIndex: number, toIndex: number) => void;
  segmentEditSettings: SegmentEditSetting[];
  segments: EditorHighlightSegment[];
  thumbnails: Record<number, string>;
}

export interface AccentProps {
  accent: string;
}

export interface ChatMessageProps extends AccentProps {
  message: AppChatMessage;
}

export interface NaturalLanguageCommandResult {
  message: string;
  status: 'success' | 'error';
  /** 삭제처럼 승인이 필요한 요청이면 true. 채팅창이 승인/거절 버튼을 보여준다. */
  needsConfirm?: boolean;
}

export interface AiAssistantProps extends AccentProps {
  onApplyCommand: (command: string, confirm?: boolean) => NaturalLanguageCommandResult | Promise<NaturalLanguageCommandResult>;
  onReset?: () => void;
  onClose?: () => void;
  /** 창이 열려 있는지. 열 때 마지막 대화가 보이게 한다. */
  open?: boolean;
  /** 대화를 저장해 두는 곳. 없으면 화면에만 남는다. */
  history?: ChatHistory;
}

export interface ChatHistory {
  load: () => Promise<SavedChatMessage[]>;
  append: (messages: SavedChatMessage[]) => Promise<void>;
  clear: () => Promise<void>;
}

export interface RoundIconButtonProps {
  active?: boolean;
  ariaLabel?: string;
  icon: IconName;
  onClick?: () => void;
  size?: number;
}

export type EditorChatMessage = AppChatMessage;
