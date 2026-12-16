import { expect, test } from '@playwright/test';
import { getPreviewPlayback } from '../src/lib/previewPlayback';

const segment = (id: number, start: number, end: number) => ({ id, sourceId: id, scenario: `장면 ${id}`, start, end });

test('preview uses the speed and mute of the clip under the playhead', () => {
  const segments = [segment(1, 10, 20), segment(2, 30, 40)];
  const settings = [{ segmentId: 1, speed: 2, muted: false }, { segmentId: 2, speed: 0.5, muted: true }];

  expect(getPreviewPlayback(5, segments, settings)).toEqual({ rate: 1, muted: false });
  expect(getPreviewPlayback(10, segments, settings)).toEqual({ rate: 2, muted: false });
  expect(getPreviewPlayback(19.9, segments, settings)).toEqual({ rate: 2, muted: false });
  expect(getPreviewPlayback(20, segments, settings)).toEqual({ rate: 1, muted: false }); // 구간이 끝나면 원래 속도
  expect(getPreviewPlayback(35, segments, settings)).toEqual({ rate: 0.5, muted: true });
});

test('overlapping clips prefer the selected one, and clips without settings play normally', () => {
  const segments = [segment(1, 0, 20), segment(2, 10, 30)];
  const settings = [{ segmentId: 2, speed: 4, muted: false }];

  expect(getPreviewPlayback(15, segments, settings).rate).toBe(1);
  expect(getPreviewPlayback(15, segments, settings, 2).rate).toBe(4);
});
