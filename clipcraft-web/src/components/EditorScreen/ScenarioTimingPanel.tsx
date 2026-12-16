import type { ScenarioSearchTiming } from '@/api/scenarios';

export interface ScenarioTimingRecord {
  scenario: string;
  /** 버튼을 누른 뒤 결과를 받을 때까지(번역·전송·대기 포함) */
  totalSeconds: number;
  timing: ScenarioSearchTiming | null;
}

export interface ScenarioTimings {
  cached?: ScenarioTimingRecord;
  noCache?: ScenarioTimingRecord;
}

const SOURCE_LABEL = { memory: '캐시', db_cache: '캐시', encoded: '새로 인코딩' } as const;

function detail({ timing }: ScenarioTimingRecord) {
  if (!timing) return null;
  const features = `영상 특징 ${timing.features_sec.toFixed(1)}초 (${SOURCE_LABEL[timing.features_source]})`;
  // 질문 캐시에 맞으면 모델을 돌리지 않으므로, 비교할 때 알아볼 수 있게 따로 적는다.
  const ground = `구간 탐색 ${timing.ground_sec.toFixed(1)}초${timing.query_cache_hits > 0 ? ' (이전 질문 결과 재사용)' : ''}`;
  return `${features} · ${ground}`;
}

/** 시연용: 마지막으로 누른 두 버튼의 소요 시간을 나란히 보여 준다. */
export default function ScenarioTimingPanel({ timings }: { timings: ScenarioTimings }) {
  const rows = [
    { key: 'cached', label: '캐시 사용', record: timings.cached },
    { key: 'noCache', label: '캐시 미사용', record: timings.noCache },
  ];
  if (rows.every((row) => !row.record)) return null;

  return (
    <dl className="mt-2 flex flex-col gap-1.5 rounded-[10px] bg-black/[0.03] px-3 py-2 text-[11.5px] leading-[1.45] tracking-[-0.1px] text-ink-72" data-testid="editor-scenario-timings">
      {rows.map(({ key, label, record }) => (
        <div key={key} data-testid={`editor-scenario-timing-${key}`}>
          <div className="flex items-baseline justify-between gap-2">
            <dt className="min-w-0 truncate">
              <span className="font-[540] text-black">{label}</span>
              {record && <span className="text-ink-56"> “{record.scenario}”</span>}
            </dt>
            <dd className="shrink-0 font-[540] text-black tabular-nums">{record ? `${record.totalSeconds.toFixed(1)}초` : '–'}</dd>
          </div>
          {record && <dd className="text-ink-56">{detail(record)}</dd>}
        </div>
      ))}
    </dl>
  );
}
