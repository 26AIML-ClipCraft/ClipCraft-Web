import { useMemo } from 'react';
import type { RecommendedScenario, RecommendedScenarioScene } from '@/api/projectJobs';
import SegmentResultView from '@/components/HighlightResult/SegmentResultView';
import type { SegmentResultItem } from '@/components/HighlightResult/SegmentResultView';

interface ScenarioRecommendViewProps {
  plan: RecommendedScenario;
  /** 영상 전체 길이(초)와 오디오 파형 */
  duration: number;
  amplitudes: number[];
  videoUrl: string;
  /** 서버에 저장된 프로젝트의 영상이면, 장면 미리보기를 서버가 뽑아 준다. */
  projectId?: string;
  backLabel: string;
  confirmLabel: string;
  saving?: boolean;
  onBack: () => void;
  onRetry: () => void;
  onConfirm: (scenes: RecommendedScenarioScene[]) => void;
}

/** 시나리오 추천 결과: 하이라이트 추출과 같은 화면에서 추천 장면을 고른다. */
export default function ScenarioRecommendView({ plan, duration, amplitudes, videoUrl, projectId, backLabel, confirmLabel, saving, onBack, onRetry, onConfirm }: ScenarioRecommendViewProps) {
  const items: SegmentResultItem[] = useMemo(() => plan.scenes.map((scene) => ({ id: scene.order, start: scene.start, end: scene.end, label: scene.description, note: scene.reason })), [plan.scenes]);

  return (
    <SegmentResultView
      items={items}
      duration={duration}
      amplitudes={amplitudes}
      videoUrl={videoUrl}
      projectId={projectId}
      text={{
        eyebrow: 'AI Scenario',
        title: plan.title || `장면 ${items.length}개를 추천해요`,
        description: plan.summary || '영상 흐름에 맞춰 장면을 골랐어요.\n쓸 장면만 체크하고 편집을 시작하세요.',
        listLabel: '추천 장면',
        hint: '선택한 장면은 시간 순서대로 이어 붙여요.',
        needSelection: '편집할 장면을 하나 이상 선택해 주세요.',
        retry: '다시 추천',
        emptyTitle: '추천할 장면을 찾지 못했어요',
        emptyDescription: '다시 추천받거나, 시나리오를 직접 적어 장면을 찾아보세요.',
      }}
      retryIcon="wand"
      ids={{ root: 'scenario-recommend', back: 'recommend-back', title: 'recommend-title', play: 'recommend-play', list: 'recommend-list', row: 'scenario-scene-row', check: 'scenario-check', actionbar: 'recommend-actionbar', summary: 'recommend-summary', retry: 'recommend-retry', confirm: 'recommend-add' }}
      backLabel={backLabel}
      confirmLabel={confirmLabel}
      saving={saving}
      onBack={onBack}
      onRetry={onRetry}
      onConfirm={(selected) => {
        const orders = new Set(selected.map((item) => item.id));
        onConfirm(plan.scenes.filter((scene) => orders.has(scene.order)));
      }}
    />
  );
}
