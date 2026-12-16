import { requestJson } from '@/api/client';
import type { SegmentAlternative } from '@/types/app';

const SCENARIO_API_URL = '/analyze/scenarios';

export interface FoundScenario {
  scenario: string;
  start: number;
  end: number;
  /** 점수가 거의 같은 다른 구간. 비슷한 장면이 없으면 빈 목록 */
  alternatives?: SegmentAlternative[];
}

/** GPU 서버가 잰 처리 시간(대기 시간 제외) */
export interface ScenarioSearchTiming {
  features_sec: number;
  ground_sec: number;
  /** 영상 특징을 가져온 곳: 메모리·저장된 캐시, 또는 새로 인코딩 */
  features_source: 'memory' | 'db_cache' | 'encoded';
  /** 비슷한 질문의 이전 결과를 다시 쓴 개수 */
  query_cache_hits: number;
}

export interface ScenarioSearchResponse {
  results: (FoundScenario | null)[];
  timing?: ScenarioSearchTiming | null;
}

/** 시연 계정인지 확인한다. 확인하지 못하면 일반 사용자로 본다. */
export async function fetchScenarioDemoAccess(): Promise<boolean> {
  try {
    const body = await requestJson<{ enabled?: boolean } | null>(`${SCENARIO_API_URL}/demo`);
    return body?.enabled === true;
  } catch {
    return false;
  }
}

/**
 * 이미 분석한 영상에서 장면을 더 찾는다(편집 화면의 "시나리오 추가").
 * 영상은 다시 올리지 않고 서버에 있는 분석용 영상(videoPath)을 쓴다.
 * 결과는 요청한 순서와 같고, 영상에서 찾지 못한 장면은 null이다.
 * noCache는 시연 계정 전용이다: 캐시 없이 영상을 처음부터 인코딩해 찾는다.
 */
export function findScenarios(videoPath: string, scenarios: string[], { noCache = false } = {}): Promise<ScenarioSearchResponse> {
  return requestJson<ScenarioSearchResponse>(SCENARIO_API_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ video_path: videoPath, scenarios, ...(noCache ? { no_cache: true } : {}) }),
  });
}
