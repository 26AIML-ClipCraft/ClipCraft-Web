import type { AspectSetting } from '@/lib/aspect';
import { requestApiV1 } from '@/api/v1Client';
import type { SubtitleSets, SubtitleStyle } from '@/lib/subtitles';
import type { EditChatMessage, EditorHighlightSegment, HighlightAnalysisData, SegmentEditSetting } from '@/types/app';

export interface ApiProject {
  id: string;
  title: string;
  status: 'analyzing' | 'completed' | 'draft' | 'editing' | 'failed';
  format: string;
  source_duration_seconds: number | null;
  exported_duration_seconds: number | null;
  scene_count: number;
  source_size_bytes: number | null;
  starred: boolean;
  preview_url: string | null;
  analysis_progress: number | null;
  created_at: string;
  updated_at: string;
  version: number;
}

export interface ProjectPatchInput {
  version: number;
  title?: string;
  starred?: boolean;
  format?: string;
}

export async function listProjects(accessToken: string): Promise<ApiProject[]> {
  const { data } = await requestApiV1<ApiProject[]>('/projects?page_size=100', {}, accessToken);
  return data;
}

export async function createProject(accessToken: string, input: { title: string; format?: string }): Promise<ApiProject> {
  const { data } = await requestApiV1<ApiProject>('/projects', { method: 'POST', body: JSON.stringify(input) }, accessToken);
  return data;
}

export async function patchProject(accessToken: string, projectId: string, input: ProjectPatchInput): Promise<ApiProject> {
  const { data } = await requestApiV1<ApiProject>(`/projects/${projectId}`, { method: 'PATCH', body: JSON.stringify(input) }, accessToken);
  return data;
}

export async function deleteProject(accessToken: string, projectId: string, version: number): Promise<void> {
  await requestApiV1<void>(`/projects/${projectId}?version=${version}`, { method: 'DELETE' }, accessToken);
}

export async function duplicateProject(accessToken: string, projectId: string, title?: string): Promise<ApiProject> {
  const { data } = await requestApiV1<ApiProject>(
    `/projects/${projectId}/duplicate`,
    { method: 'POST', body: JSON.stringify(title ? { title } : {}) },
    accessToken,
  );
  return data;
}

/** 편집 화면에서 저장·복원하는 편집 내용 (되돌리기 대상과 같다) */
export interface EditorSavedState {
  deletedSegmentIds: number[];
  extraSegments: EditorHighlightSegment[];
  segmentEditSettings: SegmentEditSetting[];
  segments: EditorHighlightSegment[];
  subtitleSets: SubtitleSets;
  subtitleStyle: SubtitleStyle;
  /** 내보낼 화면 비율. 없으면 원본 */
  aspect?: AspectSetting;
  /** 구간 썸네일(작은 JPEG data URL). 키는 `id:시작:끝` */
  thumbnails?: Record<string, string>;
}

export interface ProjectState {
  project: ApiProject;
  analysis: HighlightAnalysisData | null;
  editor: EditorSavedState | null;
  job_id: string | null;
  video: { name: string | null; url: string | null; path: string | null } | null;
}

export interface ProjectStateInput {
  analysis?: HighlightAnalysisData;
  editor?: EditorSavedState;
  job_id?: string;
  video_path?: string;
  status?: 'editing' | 'completed';
  exported_duration_seconds?: number;
  preview_url?: string;
}

export async function getProjectState(accessToken: string, projectId: string): Promise<ProjectState> {
  const { data } = await requestApiV1<ProjectState>(`/projects/${projectId}/state`, {}, accessToken);
  return data;
}

export async function saveProjectState(accessToken: string, projectId: string, input: ProjectStateInput): Promise<ApiProject> {
  const { data } = await requestApiV1<ApiProject>(`/projects/${projectId}/state`, { method: 'PUT', body: JSON.stringify(input) }, accessToken);
  return data;
}

/** 프로젝트에 저장하는 AI 어시스턴트 대화 한 줄 (화면의 id는 저장하지 않는다) */
export type SavedChatMessage = Omit<EditChatMessage, 'id'>;

export async function getProjectChat(accessToken: string, projectId: string): Promise<SavedChatMessage[]> {
  const { data } = await requestApiV1<{ messages: SavedChatMessage[] }>(`/projects/${projectId}/chat`, {}, accessToken);
  // 모양이 다른 응답을 그대로 그리면 편집 화면 전체가 멈추므로 여기서 불러오기 실패로 만든다.
  if (!Array.isArray(data?.messages)) throw new Error('저장된 대화를 읽을 수 없어요.');
  return data.messages;
}

export async function appendProjectChat(accessToken: string, projectId: string, messages: SavedChatMessage[]): Promise<void> {
  await requestApiV1<void>(`/projects/${projectId}/chat/messages`, { method: 'POST', body: JSON.stringify({ messages }) }, accessToken);
}

/** 대화와 AI가 기억하는 이전 편집을 함께 지운다. */
export async function clearProjectChat(accessToken: string, projectId: string): Promise<void> {
  await requestApiV1<void>(`/projects/${projectId}/chat`, { method: 'DELETE' }, accessToken);
}

/** <img>·<video> 주소에 실을 프로젝트 전용 단기 토큰 */
export async function getVideoToken(accessToken: string, projectId: string): Promise<string> {
  const { data } = await requestApiV1<{ token: string }>(`/projects/${projectId}/video-token`, {}, accessToken);
  return data.token;
}
