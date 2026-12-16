/** 서버(backend/app/dedup.py)의 FINGERPRINT_BLOCK과 같아야 한다 */
const FINGERPRINT_BLOCK = 32 * 1024 * 1024;

/** 서버가 고른 위치([시작, 길이])를 읽어 파일을 가지고 있음을 보인다. */
export interface UploadChallenge {
  nonce: string;
  ranges: [number, number][];
}

const toHex = (buffer: ArrayBuffer) => Array.from(new Uint8Array(buffer), (byte) => byte.toString(16).padStart(2, '0')).join('');

/** 32MB 블록마다 SHA-256을 구해 이어 붙인 뒤 다시 SHA-256. 큰 영상도 한 블록씩만 메모리에 올린다. */
export async function fileFingerprint(file: Blob, onProgress?: (ratio: number) => void): Promise<string> {
  const digests = new Uint8Array(Math.ceil(file.size / FINGERPRINT_BLOCK) * 32);
  for (let index = 0, offset = 0; offset < file.size; index += 1, offset += FINGERPRINT_BLOCK) {
    const block = await file.slice(offset, offset + FINGERPRINT_BLOCK).arrayBuffer();
    digests.set(new Uint8Array(await crypto.subtle.digest('SHA-256', block)), index * 32);
    onProgress?.(Math.min(1, (offset + block.byteLength) / file.size));
  }
  return toHex(await crypto.subtle.digest('SHA-256', digests));
}

export async function fileProof(file: Blob, challenge: UploadChallenge): Promise<string> {
  const nonce = new Uint8Array((challenge.nonce.match(/../g) ?? []).map((pair) => parseInt(pair, 16)));
  const parts = challenge.ranges.map(([offset, length]) => file.slice(offset, offset + length));
  return toHex(await crypto.subtle.digest('SHA-256', await new Blob([nonce, ...parts]).arrayBuffer()));
}
