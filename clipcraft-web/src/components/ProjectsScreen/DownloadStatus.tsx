interface DownloadStatusProps {
  /** 영상을 만들기 시작하기 전에는 null */
  percent: number | null;
  title: string;
}

/** 내려받을 영상을 만드는 동안 보이는 진행 표시. 알림(Toast)과 겹치지 않게 그 위에 둔다. */
export default function DownloadStatus({ percent, title }: DownloadStatusProps) {
  return (
    <div
      className="fixed bottom-[84px] left-1/2 z-[2000] flex max-w-[calc(100vw-32px)] -translate-x-1/2 items-center gap-2.5 rounded-full border border-black/10 bg-white px-[18px] py-3 text-[13.5px] font-[480] tracking-[-0.1px] text-black shadow-[0_10px_30px_rgba(0,0,0,0.18)]"
      data-testid="download-status"
      role="status"
    >
      <span aria-hidden="true" className="h-4 w-4 flex-none animate-spin rounded-full border-2 border-black/15 border-t-black/60" />
      <span className="truncate">“{title}”</span>
      <span className="flex-none">{percent === null ? '영상 준비 중…' : `영상 만드는 중… ${percent}%`}</span>
    </div>
  );
}
