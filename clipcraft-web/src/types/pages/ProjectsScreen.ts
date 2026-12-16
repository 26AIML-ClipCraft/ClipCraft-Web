export type ProjectStatus = 'analyzing' | 'completed' | 'draft' | 'editing' | 'failed';
export type ProjectsView = 'grid' | 'list';
export type ProjectSort = 'name' | 'updated';

export interface ProjectItem {
  duration: string;
  exported: string | null;
  format: string;
  id: string;
  palette: [string, string, string];
  previewImage?: string;
  progress?: number;
  scenes: number;
  sizeMB: number;
  starred: boolean;
  version: number;
  status: ProjectStatus;
  title: string;
  updated: string;
}

export interface ProjectActionHandlers {
  onDelete: (project: ProjectItem) => void;
  onDownload: (project: ProjectItem) => void;
  /** 지금 내려받을 영상을 만드는 프로젝트. 한 번에 하나만 만든다. */
  downloadingId: string | null;
  onDuplicate: (project: ProjectItem) => void;
  onOpen: (project: ProjectItem) => void;
  onRename: (project: ProjectItem) => void;
  onToggleStar: (project: ProjectItem) => void;
}

export interface ToastState {
  action?: {
    label: string;
    onClick: () => void;
  };
  duration?: number;
  icon?: 'check' | 'clock' | 'copy' | 'trash';
  message: string;
}
