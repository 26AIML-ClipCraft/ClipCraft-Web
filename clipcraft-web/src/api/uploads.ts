import { ApiError, authFetch, errorMessageFromBody } from '@/api/client';
import { fileFingerprint, fileProof, type UploadChallenge } from '@/api/fingerprint';
import type { ApiErrorBody } from '@/api/types';
import { loadAccessToken } from '@/lib/authStorage';

const UPLOAD_API_URL = import.meta.env.VITE_API_V1_URL || '/api/v1';
const MAX_CHUNK_RETRIES = 3;

interface UploadCreated {
  upload_id: string;
  chunk_size: number;
  /** 지문을 보냈을 때만 온다 */
  challenge?: UploadChallenge;
}

/** checking: 서버에 같은 영상이 있는지 확인 중, skipped: 있어서 전송하지 않음 */
export type UploadStage = 'checking' | 'uploading' | 'skipped';
export type UploadProgressListener = (ratio: number, stage: UploadStage) => void;

/**
 * 영상을 조각으로 나눠 올리고 upload_id를 돌려준다. 서버에 같은 영상이 이미 있으면 전송하지 않는다.
 * 프록시(Cloudflare 무료 플랜은 요청당 100MB)의 크기 제한을 피하려고 분석 API는 영상 대신 이 id를 받는다.
 * onProgress의 ratio는 checking이면 확인, uploading이면 전송의 진행률(0~1)이다.
 */
export async function uploadVideoInChunks(file: File, onProgress?: UploadProgressListener): Promise<string> {
  onProgress?.(0, 'checking');
  // 지문 계산은 HTTPS(또는 localhost)에서만 된다. 못 하면 확인 없이 그냥 올린다.
  const fingerprint = await fileFingerprint(file, (ratio) => onProgress?.(ratio, 'checking')).catch(() => undefined);

  let created = await createUpload(file, fingerprint);
  let offset = 0;
  if (created.challenge) {
    try {
      offset = await proveUpload(created.upload_id, await fileProof(file, created.challenge));
    } catch {
      // 확인에 실패해도 올리기는 되어야 한다. 서버가 아직 처리 중일 수 있으니 새 업로드로 시작한다.
      created = await createUpload(file);
    }
  }
  if (offset >= file.size) {
    onProgress?.(1, 'skipped');
    return created.upload_id;
  }

  onProgress?.(0, 'uploading');
  while (offset < file.size) {
    const chunk = file.slice(offset, Math.min(offset + created.chunk_size, file.size));
    const start = offset;
    // 조각 하나가 커서(32MB) 보내는 중에도 알린다. 다 보냈어도 서버가 받았다고 답하기 전에는 100%로 올리지 않는다.
    offset = await putChunk(created.upload_id, start, chunk, (sent) => onProgress?.(Math.min(0.99, (start + sent) / file.size), 'uploading'));
    onProgress?.(offset / file.size, 'uploading');
  }
  return created.upload_id;
}

async function createUpload(file: File, fingerprint?: string): Promise<UploadCreated> {
  const response = await authFetch(`${UPLOAD_API_URL}/uploads`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ filename: file.name, size: file.size, content_type: file.type || 'video/mp4', fingerprint }),
  });
  const body = (response.headers.get('content-type') ?? '').includes('application/json') ? await response.json() : null;
  if (!response.ok) {
    throw new ApiError(errorMessageFromBody(body as ApiErrorBody | null, `영상 업로드를 시작하지 못했어요. (${response.status})`), response.status);
  }
  const created = (body as { data: UploadCreated }).data;
  if (!created?.upload_id) throw new ApiError('업로드 응답이 올바르지 않아요.', response.status);
  return created;
}

/** 서버에 같은 영상이 있고 확인에 통과하면 파일 크기를, 아니면 0을 돌려준다. */
async function proveUpload(uploadId: string, proof: string): Promise<number> {
  const response = await authFetch(`${UPLOAD_API_URL}/uploads/${uploadId}/proof`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ proof }),
  });
  if (!response.ok) throw new ApiError(`API request failed: ${response.status}`, response.status);
  return ((await response.json()) as { data: { received: number } }).data.received;
}

/** fetch는 보내는 중인 양을 알려 주지 않아서 조각 전송만 XMLHttpRequest를 쓴다. */
function sendChunk(url: string, chunk: Blob, onSent: (bytes: number) => void): Promise<{ status: number; body: unknown }> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open('PUT', url);
    const token = loadAccessToken();
    if (token) request.setRequestHeader('Authorization', `Bearer ${token}`);
    request.upload.onprogress = (event) => onSent(Math.min(event.loaded, chunk.size));
    request.onload = () => {
      const isJson = (request.getResponseHeader('content-type') ?? '').includes('application/json');
      try {
        resolve({ status: request.status, body: isJson ? JSON.parse(request.responseText) : null });
      } catch (error) {
        reject(error);
      }
    };
    request.onerror = () => reject(new Error('영상 업로드에 실패했어요.'));
    request.onabort = request.onerror;
    request.send(chunk);
  });
}

async function putChunk(uploadId: string, offset: number, chunk: Blob, onSent: (bytes: number) => void): Promise<number> {
  let lastError: unknown;
  for (let attempt = 0; attempt < MAX_CHUNK_RETRIES; attempt += 1) {
    try {
      const { status, body } = await sendChunk(`${UPLOAD_API_URL}/uploads/${uploadId}?offset=${offset}`, chunk, onSent);
      if (status >= 200 && status < 300) return (body as { data: { received: number } }).data.received;

      // 서버가 이미 이 조각을 받았다면(응답만 놓친 경우) 서버가 알려준 위치부터 이어간다.
      if (status === 409) {
        const received = Number((body as ApiErrorBody | null)?.error && (body as { error: { details?: { reason: string }[] } }).error.details?.[0]?.reason);
        if (Number.isFinite(received) && received >= offset + chunk.size) return received;
      }
      throw new ApiError(errorMessageFromBody(body as ApiErrorBody | null, `영상 업로드에 실패했어요. (${status})`), status);
    } catch (error) {
      lastError = error;
      if (error instanceof ApiError && error.status >= 400 && error.status < 500) throw error; // 재시도해도 소용없는 오류
      await new Promise((resolve) => window.setTimeout(resolve, 800 * (attempt + 1)));
    }
  }
  throw lastError instanceof Error ? lastError : new Error('영상 업로드에 실패했어요.');
}
