import { useEffect, useRef, useState } from 'react';

export const CONTACT_EMAIL = 'minyeong2675@gmail.com';
const SUBJECT = encodeURIComponent('[ClipCraft] 문의');
const MAILTO_URL = `mailto:${CONTACT_EMAIL}?subject=${SUBJECT}`;
const GMAIL_URL = `https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(CONTACT_EMAIL)}&su=${SUBJECT}`;

const action =
  'flex w-full cursor-pointer items-center justify-center rounded-full border border-black/12 px-4 py-2.5 text-[13.5px] font-[540] tracking-[-0.1px] no-underline transition-colors';

/** 문의 메일을 보내는 방법을 고르는 창. 메일 앱이 없는 환경에서도 Gmail이나 주소 복사를 쓸 수 있다. */
export default function ContactModal({ onClose }: { onClose: () => void }) {
  const [copyState, setCopyState] = useState<'idle' | 'copied' | 'failed'>('idle');
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [onClose]);

  const copyAddress = async () => {
    try {
      await navigator.clipboard.writeText(CONTACT_EMAIL);
      setCopyState('copied');
    } catch {
      setCopyState('failed');
    }
  };

  return (
    <div className="fixed inset-0 z-[1000] flex animate-[overlayIn_0.18s_ease] items-center justify-center bg-[rgba(0,0,0,0.32)] p-6 backdrop-blur" onClick={onClose}>
      <div
        aria-labelledby="contact-title"
        aria-modal="true"
        className="relative w-full max-w-[400px] animate-[modalIn_0.2s_cubic-bezier(0.16,1,0.3,1)] rounded-2xl bg-white p-7 text-black shadow-[0_20px_60px_rgba(0,0,0,0.18)]"
        data-testid="contact-modal"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
      >
        <button aria-label="닫기" className="absolute right-4 top-4 cursor-pointer border-0 bg-transparent p-1 text-[18px] leading-none text-black/40 hover:text-black/75" onClick={onClose} ref={closeRef} type="button">
          ×
        </button>
        <h3 className="mb-2 text-xl font-[620] tracking-[-0.4px]" id="contact-title">
          문의하기
        </h3>
        <p className="mb-4 text-[13.5px] leading-[1.6] tracking-[-0.1px] text-black/55">아래 이메일로 문의를 남겨 주세요.</p>
        <div className="mb-4 select-all break-all rounded-xl bg-[#f6f6f5] px-4 py-3 text-center text-[15px] font-[540] tracking-[-0.2px]">{CONTACT_EMAIL}</div>
        <div className="flex flex-col gap-2">
          <a className={`${action} bg-black text-white hover:bg-[#222]`} href={MAILTO_URL}>
            메일 앱으로 보내기
          </a>
          <a className={`${action} bg-white text-black hover:bg-[#f5f5f5]`} href={GMAIL_URL} rel="noreferrer" target="_blank">
            Gmail에서 쓰기
          </a>
          <button className={`${action} bg-white text-black hover:bg-[#f5f5f5]`} onClick={() => void copyAddress()} type="button">
            {copyState === 'copied' ? '주소를 복사했어요' : '이메일 주소 복사'}
          </button>
        </div>
        {copyState === 'failed' && <p className="mt-2 text-center text-[12px] text-[#dc2626]">복사하지 못했어요. 주소를 눌러 선택해 주세요.</p>}
      </div>
    </div>
  );
}
