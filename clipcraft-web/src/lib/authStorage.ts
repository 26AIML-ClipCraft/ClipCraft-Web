import type { AuthTokens } from '@/api/auth';

const ACCESS_TOKEN_KEY = 'auth-access-token';
const REFRESH_TOKEN_KEY = 'auth-refresh-token';
const ACCESS_EXPIRES_AT_KEY = 'auth-access-expires-at';

const TOKEN_KEYS = [ACCESS_TOKEN_KEY, REFRESH_TOKEN_KEY, ACCESS_EXPIRES_AT_KEY];

// "로그인 상태 유지"를 켜면 localStorage(브라우저를 닫아도 남음), 끄면 sessionStorage(이 탭을 닫으면 사라짐)에 둔다.
// 이 탭에 sessionStorage 로그인이 있으면 그것을 쓴다.
function activeStorage(): Storage {
  return window.sessionStorage.getItem(REFRESH_TOKEN_KEY) !== null ? window.sessionStorage : window.localStorage;
}

function removeTokens(storage: Storage): void {
  TOKEN_KEYS.forEach((key) => storage.removeItem(key));
}

function readItem(key: string): string | null {
  if (typeof window === 'undefined') return null;

  try {
    return activeStorage().getItem(key);
  } catch {
    return null;
  }
}

export function loadAccessToken(): string | null {
  return readItem(ACCESS_TOKEN_KEY);
}

export function loadRefreshToken(): string | null {
  return readItem(REFRESH_TOKEN_KEY);
}

/** 액세스 토큰이 만료되는 시각(이 기기의 시계 기준, ms). 모르면 null */
export function loadAccessTokenExpiresAt(): number | null {
  const value = Number(readItem(ACCESS_EXPIRES_AT_KEY));
  return value > 0 ? value : null;
}

/** remember는 로그인·가입할 때만 넘긴다. 갱신할 때는 넘기지 않아 지금 저장한 곳에 그대로 둔다. */
export function saveTokens({ access_token: accessToken, refresh_token: refreshToken, expires_in: expiresIn }: AuthTokens, remember?: boolean): void {
  try {
    let storage = activeStorage();
    if (remember !== undefined) {
      storage = remember ? window.localStorage : window.sessionStorage;
      // 새 로그인이 이전 로그인을 대신한다. 유지를 껐는데 예전 로그인이 브라우저에 남으면 안 된다.
      removeTokens(remember ? window.sessionStorage : window.localStorage);
    }
    // 서버 시각과 기기 시계가 어긋나도 맞도록, 받은 시점에 유효 시간(초)을 더해 둔다.
    storage.setItem(ACCESS_EXPIRES_AT_KEY, String(Date.now() + expiresIn * 1000));
    storage.setItem(ACCESS_TOKEN_KEY, accessToken);
    storage.setItem(REFRESH_TOKEN_KEY, refreshToken);
  } catch {
    // Web Storage may be unavailable in restricted browser contexts.
  }
}

export function clearTokens(): void {
  try {
    removeTokens(activeStorage());
  } catch {
    // Web Storage may be unavailable in restricted browser contexts.
  }
}
