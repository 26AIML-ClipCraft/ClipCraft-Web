import SegmentResultView from '@/components/HighlightResult/SegmentResultView';
import { buildEditorAnalysis } from '@/lib/highlights';
import type { HighlightAnalysisResult, HighlightExtractionResult } from '@/types/app';

interface HighlightResultScreenProps {
  extraction: HighlightExtractionResult;
  jobId?: string;
  projectName?: string;
  videoPath?: string;
  videoUrl: string;
  videoName: string;
  onBack: () => void;
  onRetry: () => void;
  onNext: (analysis: HighlightAnalysisResult) => void;
  /** 기본은 "시나리오 입력으로" (업로드 흐름). 편집 화면에서 연 경우 바꿔 쓴다. */
  backLabel?: string;
  startLabel?: string;
  /** 서버에 저장된 프로젝트의 영상이면, 구간 미리보기를 서버가 뽑아 준다. */
  projectId?: string;
}

export default function HighlightResultScreen({ extraction, jobId, projectName, videoPath, videoUrl, videoName, onBack, onRetry, onNext, backLabel = '시나리오 입력으로', startLabel = '선택한 구간으로 편집 시작', projectId }: HighlightResultScreenProps) {
  const { highlights, duration, amplitudes } = extraction;

  return (
    <SegmentResultView
      items={highlights}
      duration={duration}
      amplitudes={amplitudes}
      videoUrl={videoUrl}
      projectId={projectId}
      text={{
        eyebrow: 'Highlights',
        title: `하이라이트 ${highlights.length}곳을 찾았어요`,
        description: '영상 처음부터 끝까지 훑어서 반응이 컸던 구간을 골랐어요.\n쓸 구간만 체크하고 편집을 시작하세요.',
        listLabel: '하이라이트 구간',
        hint: '선택한 구간은 시간 순서대로 이어 붙여요.',
        needSelection: '편집할 구간을 하나 이상 선택해 주세요.',
        retry: '다시 추출',
        emptyTitle: '하이라이트를 찾지 못했어요',
        emptyDescription: '반응이 큰 구간이 뚜렷하지 않은 영상이에요. 다시 추출하거나, 시나리오로 장면을 직접 찾아보세요.',
      }}
      retryIcon="zap"
      ids={{ root: 'highlight-result', back: 'highlight-back', title: 'highlight-title', play: 'highlight-play', list: 'highlight-list', row: 'highlight-row', check: 'highlight-check', actionbar: 'highlight-actionbar', summary: 'highlight-summary', retry: 'highlight-retry', confirm: 'highlight-start-editing' }}
      backLabel={backLabel}
      confirmLabel={startLabel}
      onBack={onBack}
      onRetry={onRetry}
      onConfirm={(selected) => onNext(buildEditorAnalysis(extraction, new Set(selected.map((item) => item.id)), { jobId, projectName, videoPath, videoUrl, videoName }))}
    />
  );
}
