import { useEffect, useState } from 'react';
import type { KeyboardEvent } from 'react';
import { fetchScenarioDemoAccess } from '@/api/scenarios';
import type { ScenarioSearchTiming } from '@/api/scenarios';
import ScenarioTimingPanel from '@/components/EditorScreen/ScenarioTimingPanel';
import type { ScenarioTimings } from '@/components/EditorScreen/ScenarioTimingPanel';
import Icon from '@/components/Icon';
import MonoLabel from '@/components/MonoLabel';
import { icons } from '@/components/icons';

export interface ScenarioAddResult {
  /** 사용자에게 보여 줄 실패 문구. 추가했으면 null */
  failure: string | null;
  /** 서버가 검색을 끝냈을 때만 있다 */
  timing?: ScenarioSearchTiming | null;
}

type SearchMode = keyof ScenarioTimings;

interface ScenarioAddBarProps {
  accent: string;
  /** 영상에서 장면을 찾아 목록에 넣는다. noCache는 시연 계정의 "캐시 없이 찾기"다. */
  onAdd: (scenario: string, noCache: boolean) => Promise<ScenarioAddResult>;
  /** 영상에서 시나리오를 추천받는 화면으로 간다. 없으면 버튼을 보이지 않는다. */
  onOpenRecommend?: () => void;
  /** 영상 전체에서 하이라이트를 추출하는 화면으로 간다. 없으면 버튼을 보이지 않는다. */
  onOpenHighlights?: () => void;
}

/** 편집 화면에서 시나리오(찾고 싶은 장면)를 하나 더 입력해 구간 목록 끝에 추가한다. */
export default function ScenarioAddBar({ accent, onAdd, onOpenRecommend, onOpenHighlights }: ScenarioAddBarProps) {
  const [value, setValue] = useState('');
  const [focused, setFocused] = useState(false);
  const [running, setRunning] = useState<SearchMode | null>(null);
  const [error, setError] = useState<string | null>(null);
  // 시연 계정에만 "캐시 없이 찾기" 버튼과 소요 시간을 보인다.
  const [demo, setDemo] = useState(false);
  const [timings, setTimings] = useState<ScenarioTimings>({});
  const [elapsed, setElapsed] = useState(0);
  const busy = running !== null;

  useEffect(() => {
    let cancelled = false;
    void fetchScenarioDemoAccess().then((enabled) => {
      if (!cancelled) setDemo(enabled);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!demo || !running) return;
    const started = performance.now();
    setElapsed(0);
    const timer = window.setInterval(() => setElapsed((performance.now() - started) / 1000), 100);
    return () => window.clearInterval(timer);
  }, [demo, running]);

  const submit = async (mode: SearchMode = 'cached') => {
    const text = value.trim();
    if (!text || busy) return;

    setRunning(mode);
    setError(null);
    setTimings((current) => ({ ...current, [mode]: undefined }));
    const started = performance.now();
    const { failure, timing } = await onAdd(text, mode === 'noCache');
    setRunning(null);

    // 이미 있는 구간이어도 검색 시간은 비교에 쓸 수 있으므로 서버가 시간을 알려 주면 기록한다.
    if (timing) setTimings((current) => ({ ...current, [mode]: { scenario: text, totalSeconds: (performance.now() - started) / 1000, timing } }));
    if (failure) setError(failure);
    // 시연 중에는 같은 문장으로 다른 버튼도 눌러 보도록 입력을 남긴다.
    else if (!demo) setValue('');
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  };

  const canSubmit = value.trim().length > 0 && !busy;
  const searchingLabel = demo ? `찾는 중... ${elapsed.toFixed(1)}초` : '찾는 중...';

  return (
    <div className="ed-foot border-t border-line-soft bg-white px-4 py-3" data-testid="editor-scenario-add">
      {(onOpenRecommend || onOpenHighlights) && (
        <div className="mb-3 flex flex-wrap gap-2">
          {onOpenRecommend && (
            <button
              className="inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-full border border-line-soft bg-white px-3 py-2 text-[12.5px] font-[500] tracking-[-0.1px] text-ink-72 transition-colors hover:bg-black/[0.03]"
              data-testid="editor-open-recommend"
              onClick={onOpenRecommend}
              type="button"
            >
              <Icon d={icons.wand} size={13} stroke="currentColor" strokeWidth={2} />
              AI 시나리오 추천
            </button>
          )}
          {onOpenHighlights && (
            <button
              className="inline-flex flex-1 cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-full border border-line-soft bg-white px-3 py-2 text-[12.5px] font-[500] tracking-[-0.1px] text-ink-72 transition-colors hover:bg-black/[0.03]"
              data-testid="editor-open-highlights"
              onClick={onOpenHighlights}
              type="button"
            >
              <Icon d={icons.zap} size={13} stroke="currentColor" strokeWidth={2} />
              하이라이트 추출
            </button>
          )}
        </div>
      )}
      <div className="mb-2 flex flex-wrap items-center justify-between gap-x-2">
        <MonoLabel>시나리오 추가</MonoLabel>
        <span className="text-[11px] text-ink-56">영상에서 찾아 목록 끝에 넣어요</span>
      </div>
      <div className="flex flex-wrap gap-2">
        <div
          className="flex min-w-[150px] flex-1 items-center gap-2 rounded-[10px] bg-white px-3 py-2 transition-colors"
          style={{ border: `1.5px solid ${error ? '#dc2626' : focused ? accent : 'rgba(0,0,0,0.12)'}` }}
        >
          <Icon d={icons.search} size={14} stroke={focused ? accent : 'rgba(0,0,0,0.4)'} />
          <input
            aria-label="추가할 장면"
            className="min-w-0 flex-1 border-0 bg-transparent text-[13px] tracking-[-0.1px] text-black outline-none placeholder:text-ink-56 disabled:opacity-60"
            data-testid="editor-scenario-input"
            disabled={busy}
            onBlur={() => setFocused(false)}
            onChange={(event) => {
              setValue(event.target.value);
              if (error) setError(null);
            }}
            onFocus={() => setFocused(true)}
            onKeyDown={handleKeyDown}
            placeholder="찾고 싶은 장면 (예: 김치를 넣고 볶는 장면)"
            value={value}
          />
        </div>
        <button
          className="inline-flex shrink-0 items-center gap-1.5 rounded-full border-0 px-4 py-2 text-[13px] whitespace-nowrap font-[480] tracking-[-0.1px] text-white transition-opacity focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-dashed focus-visible:outline-black"
          data-testid="editor-scenario-add-button"
          disabled={!canSubmit}
          onClick={() => void submit()}
          style={{ background: canSubmit || running === 'cached' ? accent : 'rgba(0,0,0,0.08)', color: canSubmit || running === 'cached' ? '#fff' : 'rgba(0,0,0,0.4)', cursor: canSubmit ? 'pointer' : busy ? 'progress' : 'not-allowed', opacity: running === 'cached' ? 0.85 : 1 }}
          type="button"
        >
          {running === 'cached' ? (
            <span className="inline-block h-3.5 w-3.5 rounded-full" style={{ border: '2px solid rgba(255,255,255,0.35)', borderTopColor: '#fff', animation: 'ccspin 0.8s linear infinite' }} />
          ) : (
            <Icon d={icons.plus} size={13} strokeWidth={2} />
          )}
          {running === 'cached' ? searchingLabel : '찾아서 추가'}
        </button>
      </div>
      {demo && (
        <button
          className="mt-2 inline-flex w-full cursor-pointer items-center justify-center gap-1.5 rounded-full border border-dashed border-black/30 bg-white px-4 py-2 text-[12.5px] font-[500] tracking-[-0.1px] text-ink-72 transition-colors hover:bg-black/[0.03] disabled:cursor-not-allowed disabled:opacity-50"
          data-testid="editor-scenario-add-nocache-button"
          disabled={!canSubmit}
          onClick={() => void submit('noCache')}
          type="button"
        >
          {running === 'noCache' && <span className="inline-block h-3.5 w-3.5 rounded-full" style={{ border: '2px solid rgba(0,0,0,0.15)', borderTopColor: 'rgba(0,0,0,0.6)', animation: 'ccspin 0.8s linear infinite' }} />}
          {running === 'noCache' ? searchingLabel : '캐시 없이 찾아서 추가 (시연용)'}
        </button>
      )}
      {error && (
        <p className="mt-2 text-xs leading-[1.5] tracking-[-0.1px] text-danger-ink" data-testid="editor-scenario-error" role="alert">
          {error}
        </p>
      )}
      {demo && <ScenarioTimingPanel timings={timings} />}
    </div>
  );
}
