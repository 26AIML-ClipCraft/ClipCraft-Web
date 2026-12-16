import type { PendingHighlightAnalysis } from '@/types/app';

export interface UploadScreenProps {
  initialProjectName?: string;
  /** 다음 화면으로 넘어갈 준비(프로젝트 생성)가 끝나면 끝난다 */
  onNext: (request: PendingHighlightAnalysis) => void | Promise<void>;
  onBack: () => void;
}

export type UploadStatus = 'idle' | 'loading' | 'success';

export interface UploadedVideo {
  file: File;
  fileName: string;
  duration: number;
  durationLabel: string;
  sizeLabel: string;
  thumbnailUrl: string;
  objectUrl: string;
}
