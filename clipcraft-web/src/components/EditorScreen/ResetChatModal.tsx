import { useEffect, useRef } from 'react';
import Icon from '@/components/Icon';
import PillButton from '@/components/PillButton';
import { icons } from '@/components/icons';

interface ResetChatModalProps {
  onCancel: () => void;
  onConfirm: () => void;
}

const focusRing = 'focus-visible:ring-2 focus-visible:ring-black/40 focus-visible:ring-offset-2';

export default function ResetChatModal({ onCancel, onConfirm }: ResetChatModalProps) {
  const actionsRef = useRef<HTMLDivElement>(null);

  // 실수로 Enter를 눌러도 지워지지 않게 처음 초점은 취소에 둔다.
  useEffect(() => {
    actionsRef.current?.querySelector('button')?.focus();
  }, []);

  return (
    <div
      className="fixed inset-0 z-[2100] flex animate-[overlayIn_0.18s_ease] items-center justify-center bg-[rgba(0,0,0,0.32)] p-6 backdrop-blur"
      onClick={onCancel}
      // 편집 화면의 단축키(스페이스 재생 등)가 확인 창에서는 동작하지 않게 한다.
      onKeyDown={(event) => {
        event.stopPropagation();
        if (event.key === 'Escape') onCancel();
      }}
    >
      <div
        aria-labelledby="reset-chat-title"
        aria-modal="true"
        className="w-full max-w-[420px] animate-[modalIn_0.2s_cubic-bezier(0.16,1,0.3,1)] rounded-2xl bg-white p-7 shadow-[0_20px_60px_rgba(0,0,0,0.18)]"
        data-testid="chat-reset-modal"
        onClick={(event) => event.stopPropagation()}
        role="alertdialog"
        tabIndex={-1}
      >
        <div className="mb-[18px] flex h-12 w-12 items-center justify-center rounded-[14px] bg-[rgba(239,68,68,0.1)]">
          <Icon d={icons.trash} size={22} stroke="#dc2626" />
        </div>
        <h3 className="mb-2 text-xl font-[620] tracking-[-0.4px]" id="reset-chat-title">
          대화 기록을 초기화할까요?
        </h3>
        <p className="mb-1.5 text-[13.5px] leading-[1.6] tracking-[-0.1px] text-[rgba(0,0,0,0.55)]">
          이 프로젝트의 AI 어시스턴트 대화와 AI가 기억하는 이전 편집 내용이 삭제됩니다. 영상에 이미 적용한 편집은 그대로 남습니다.
        </p>
        <p className="mb-[22px] text-xs tracking-[-0.1px] text-[rgba(220,38,38,0.85)]">이 작업은 되돌릴 수 없습니다.</p>
        <div className="flex justify-end gap-2" ref={actionsRef}>
          <PillButton className={focusRing} onClick={onCancel} small testId="chat-reset-cancel" variant="glass">
            취소
          </PillButton>
          <PillButton className={focusRing} icon="trash" onClick={onConfirm} small testId="chat-reset-confirm" variant="danger">
            초기화
          </PillButton>
        </div>
      </div>
    </div>
  );
}
