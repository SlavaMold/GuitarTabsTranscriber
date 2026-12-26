from bisect import bisect_right
from dataclasses import replace
from pathlib import Path
from time import monotonic_ns

import av
from PySide6.QtCore import QFile, Qt, QThreadPool, QTimer, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..audio.timeline_playback import TimelinePlayback
from ..rhythm import ProjectSettings
from ..scene import HISTORY_LIMIT, TRACK_KINDS, ClipState, MediaKind, SceneDocument, SceneState, TrackKind, TrackState
from ..timeline import MAX_TRACKS_PER_KIND, Clip, read_clip_header, split_clip, step_position
from ..video.timeline_preview import TimelinePreview
from .clip_loader import ClipLoader
from .timeline_canvas import RULER_HEIGHT, RecordingSpan, TimelineCanvas, time_label
from .track_row import TRACK_HEIGHT, TrackRow


class TracksPanel(QWidget):
    preview_frame = Signal(QImage)
    playback_error = Signal(str)
    live_requested = Signal()
    history_changed = Signal(bool, bool)
    settings_changed = Signal(object)
    metronome_toggled = Signal(bool)
    transport_changed = Signal(bool, "qlonglong")
    transport_position = Signal("qlonglong")

    def __init__(self, audio_directory: Path, video_directory: Path) -> None:
        super().__init__()
        self._directories = {"audio": audio_directory, "video": video_directory}
        self._numbers = dict.fromkeys(TRACK_KINDS, 0)
        self._rows: list[TrackRow] = []
        self._undo: list[SceneState] = []
        self._redo: list[SceneState] = []
        self._committed = SceneState()
        self._saved_state = SceneState()
        self._clip_details: dict[tuple[TrackKind, Path], Clip] = {}
        self._jobs: dict[int, tuple[TrackKind, ClipLoader]] = {}
        self._job_serial = 0
        self._editing_enabled = True
        self._preview_enabled = False
        self._recording_play_from: int | None = None
        self._revision = 0
        self._preview_key: tuple[Path, int] | None = None
        self._preview = TimelinePreview(self)
        self._preview.frame_ready.connect(self._display_frame)
        self._preview.failed.connect(self._preview_failed)
        self._playback = TimelinePlayback(self)
        self._playback.position_changed.connect(self._playback_position)
        self._playback.failed.connect(self.playback_error)

        self._canvas = TimelineCanvas(self._rows)
        self._temporary_rows: set[TrackRow] = set()
        self._recording_timer = QTimer(self, interval=33)
        self._recording_timer.timeout.connect(self._update_recording)
        self._canvas.seek_requested.connect(self._seek)
        self._canvas.step_requested.connect(self._step)
        self._canvas.drag_started.connect(self._playback.pause)
        self._canvas.drag_finished.connect(self._remember_edit)
        self._canvas.clip_moved.connect(self._media_changed)
        self._canvas.split_requested.connect(self._split_clip)
        self._canvas.delete_requested.connect(self._remove_clip)

        title = QLabel("Дорожки")
        title.setObjectName("sectionTitle")
        self._add = QPushButton("+")
        self._add.setObjectName("addTrackButton")
        self._add.setAccessibleName("Добавить дорожку")
        self._add.setToolTip("Добавить дорожку")
        menu = QMenu(self._add)
        self._track_actions = {
            kind: menu.addAction(label, lambda checked=False, kind=kind: self.add_track(kind))
            for kind, label in zip(TRACK_KINDS, ("Аудиодорожка", "Видеодорожка", "Tab-дорожка"))
        }
        self._add.setMenu(menu)

        header = QHBoxLayout()
        header.addWidget(title)
        header.addWidget(self._add)
        header.addStretch()
        metronome = QPushButton("Метроном")
        metronome.setObjectName("metronomeButton")
        metronome.setCheckable(True)
        metronome.setToolTip("Включить или отключить метроном")
        metronome.toggled.connect(self.metronome_toggled)
        header.addWidget(metronome)
        self._time = QLabel(time_label(0))
        self._time.setObjectName("timelineTime")
        header.addWidget(self._time)
        for text, direction, grid in (("‹ Сетка", -1, True), ("‹ Кадр", -1, False),
                                      ("Кадр ›", 1, False), ("Сетка ›", 1, True)):
            button = QPushButton(text)
            button.setObjectName("timelineButton")
            button.setToolTip("Шаг по сетке проекта" if grid else "Шаг по кадрам видеоклипа")
            button.clicked.connect(lambda _=False, d=direction, g=grid: self._step(d, g))
            header.addWidget(button)
        self._play = QPushButton("Воспроизвести")
        self._play.setObjectName("timelineButton")
        self._play.setEnabled(False)
        self._play.clicked.connect(self.toggle_playback)
        self._playback.playing_changed.connect(self._playing_changed)
        header.addWidget(self._play)

        controls = QWidget()
        controls.setObjectName("trackHeaders")
        controls.setFixedWidth(208)
        self._row_layout = QVBoxLayout(controls)
        self._row_layout.setContentsMargins(0, 0, 0, 0)
        self._row_layout.setSpacing(0)
        header_space = QWidget()
        header_space.setFixedHeight(RULER_HEIGHT)
        self._row_layout.addWidget(header_space)
        self._row_layout.addStretch()
        self._horizontal = QScrollArea()
        self._horizontal.setFrameShape(QFrame.Shape.NoFrame)
        self._horizontal.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._horizontal.setWidgetResizable(True)
        self._horizontal.setWidget(self._canvas)
        self._content = QWidget()
        self._content.setObjectName("tracksContent")
        body = QHBoxLayout(self._content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(controls)
        body.addWidget(self._horizontal, 1)
        scroll = self._vertical = QScrollArea()
        scroll.setObjectName("tracksArea")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._content)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addLayout(header)
        layout.addWidget(scroll, 1)

    def add_track(
        self, kind: TrackKind, *, number: int | None = None, volume: int = 100, remember: bool = True,
    ) -> TrackRow | None:
        if self._track_count(kind) >= MAX_TRACKS_PER_KIND:
            return None
        number = number if number is not None else self._numbers[kind] + 1
        self._numbers[kind] = max(self._numbers[kind], number)
        row = TrackRow(kind, number, self._directories.get(kind))
        row.set_volume(volume)
        row.remove_requested.connect(lambda: self._remove_track(row))
        if kind != "tab":
            row.file_requested.connect(lambda path: self._append_files([(kind, path)], row))
        row.gain_edited.connect(self._remember_edit)
        self._row_layout.insertWidget(len(self._rows) + 1, row)
        self._rows.append(row)
        row.set_editing_enabled(self._editing_enabled)
        row.show()
        if remember:
            self._media_changed()
            self._remember_edit()
        return row

    def _track_count(self, kind: TrackKind) -> int:
        return sum(row.kind == kind for row in self._rows)

    def _update_actions(self) -> None:
        for kind, action in self._track_actions.items():
            action.setEnabled(self._track_count(kind) < MAX_TRACKS_PER_KIND)
        self._add.setEnabled(self._editing_enabled and any(action.isEnabled() for action in self._track_actions.values()))
        self.history_changed.emit(self._editing_enabled and bool(self._undo), self._editing_enabled and bool(self._redo))

    def set_editing_enabled(self, enabled: bool) -> None:
        if enabled == self._editing_enabled:
            return
        self._editing_enabled = enabled
        self._canvas.editing_enabled = enabled
        self._play.setEnabled(enabled and self._duration() > 0)
        self._update_actions()
        if not enabled:
            self.show_live()
        for row in self._rows:
            row.set_editing_enabled(enabled)

    def prepare_recording(self, *kinds: MediaKind) -> None:
        position = self._duration()
        last_row = None
        for kind in kinds:
            if self._recording_row(kind) is not None:
                continue
            row = self._recording_track(kind)
            if row is None:
                row = self.add_track(kind, remember=False)
                if row is None:
                    continue
                self._temporary_rows.add(row)
            self._canvas.recording[row] = RecordingSpan(position, position)
            last_row = row
        if last_row is not None:
            self._media_changed()
            self._update_recording()
            self._vertical.ensureWidgetVisible(last_row, 0, 0)

    def recording_started(self, kind: MediaKind) -> None:
        row = self._recording_row(kind)
        if row is not None and self._canvas.recording[row].started_ns is None:
            self._canvas.recording[row].started_ns = monotonic_ns()
            if not self._recording_timer.isActive():
                self._recording_timer.start()
                self.transport_changed.emit(True, self._canvas.position)

    def recording_stopped(self, kind: MediaKind) -> None:
        row = self._recording_row(kind)
        if row is not None:
            self._update_recording()
            self._canvas.recording[row].started_ns = None
        if self._recording_timer.isActive() and not any(
            span.started_ns is not None for span in self._canvas.recording.values()
        ):
            self._recording_timer.stop()
            self.transport_changed.emit(False, self._canvas.position)

    def _recording_row(self, kind: TrackKind) -> TrackRow | None:
        return next((row for row in self._canvas.recording if row.kind == kind), None)

    def _update_recording(self) -> None:
        now = monotonic_ns()
        for span in self._canvas.recording.values():
            if span.started_ns is not None:
                span.end = span.start + (now - span.started_ns) // 1_000
        if self._canvas.recording:
            recording_end = max(span.end for span in self._canvas.recording.values())
            self._show_recording_position(max(self._duration(), recording_end))
            if self._recording_timer.isActive():
                self.transport_position.emit(self._canvas.position)

    def _show_recording_position(self, position: int) -> None:
        self._canvas.position = position
        self._canvas.update_extent()
        self._time.setText(time_label(position))
        self._time.setToolTip("")
        self._follow_cursor(recording=True)

    def finish_recording(self, files: dict[MediaKind, Path | None]) -> bool:
        inserted = True
        added = False
        for kind, path in files.items():
            self.recording_stopped(kind)
            row = self._recording_row(kind)
            position = self._canvas.recording.pop(row).start if row is not None else self._duration()
            clip = self._import_clip(kind, path, position, row) if path is not None else None
            if path is not None and clip is None:
                inserted = False
            if clip is not None:
                added = True
                self._recording_play_from = clip.start
            if row is not None and row in self._temporary_rows:
                self._temporary_rows.remove(row)
                if clip is None:
                    self._discard_row(row)
                    self._numbers[kind] = row.number - 1
        self._media_changed()
        recording = bool(self._canvas.recording)
        if recording:
            self._update_recording()
        else:
            position = self._duration() if added else self._committed.position
            self._show_recording_position(position)
        if added:
            self._remember_edit()
            if recording:
                self._committed = replace(self._committed, position=self._duration())
        return inserted

    def _append_files(self, files: list[tuple[MediaKind, Path]], target: TrackRow | None = None) -> bool:
        position = self._duration()
        added = sum(self._import_clip(kind, path, position, target) is not None for kind, path in files)
        if added:
            self._media_changed()
            self._remember_edit()
            if self._editing_enabled:
                self._seek(position)
            else:
                self._set_position(position)
            self._follow_cursor()
        return added == len(files)

    def _import_clip(
        self, kind: MediaKind, filename: Path, position: int, row: TrackRow | None,
    ) -> Clip | None:
        path = filename.absolute()
        try:
            clip = read_clip_header(path, video=kind == "video")
        except (av.error.FFmpegError, OSError, ValueError) as error:
            self.playback_error.emit(f"Не удалось открыть {path.name}: {error}")
            return None
        row = row or self._recording_track(kind) or self.add_track(kind, remember=False)
        if row is None:
            return None
        clip.start = position
        row.clips.append(clip)
        self._load_details(kind, clip)
        return clip

    def _load_details(self, kind: TrackKind, clip: Clip) -> None:
        source = (kind, clip.path)
        details = self._clip_details.get(source)
        if details is not None:
            self._apply_details(clip, details, "")
        elif not clip.path.is_file():
            clip.problem = "Исходный файл отсутствует."
        elif not any(job_kind == kind and job.path == clip.path for job_kind, job in self._jobs.values()):
            self._job_serial += 1
            job = ClipLoader(clip.path, video=kind == "video", serial=self._job_serial)
            self._jobs[self._job_serial] = (kind, job)
            job.result.ready.connect(self._details_ready)
            QThreadPool.globalInstance().start(job)

    @Slot(int, object, str)
    def _details_ready(self, serial: int, details: Clip | None, error: str) -> None:
        work = self._jobs.pop(serial, None)
        if work is None:
            return
        kind, job = work
        if details is not None:
            self._clip_details[(kind, job.path)] = details
        for row in self._rows:
            for clip in row.clips:
                if row.kind == kind and clip.path == job.path:
                    self._apply_details(clip, details, error)
            row.update_media()
        self._canvas.update()
        if self._preview_enabled:
            self._request_preview()

    @staticmethod
    def _apply_details(clip: Clip, details: Clip | None, error: str) -> None:
        clip.problem = error
        if details is not None:
            if clip.source_end > details.source_duration + 1:
                clip.problem = "Длительность исходного файла изменилась."
            clip.waveform = details.waveform
            clip.frame_times = details.frame_times
            clip.video_origin = details.video_origin

    def show_live(self) -> None:
        self._playback.pause()
        self._preview_enabled = False
        self._revision += 1
        self._preview_key = None
        self._preview.release(self._revision)
        self.live_requested.emit()

    def shutdown(self) -> None:
        self.show_live()
        self._cancel_jobs()
        self._preview.shutdown()

    def _duration(self) -> int:
        return max((clip.end for row in self._rows for clip in row.clips), default=0)

    def _videos(self) -> list[Clip]:
        return [clip for row in self._rows if row.kind == "video" for clip in row.clips if not clip.problem]

    def audio_clips(self) -> tuple[ClipState, ...]:
        return tuple(sorted(
            (ClipState.from_clip(clip) for row in self._rows if row.kind == "audio" for clip in row.clips),
            key=lambda clip: clip.start,
        ))

    @property
    def project_settings(self) -> ProjectSettings:
        return self._canvas.settings

    def set_project_settings(self, settings: ProjectSettings) -> None:
        if settings != self.project_settings:
            self._apply_settings(settings)
            self._remember_edit()

    def _apply_settings(self, settings: ProjectSettings) -> None:
        self._canvas.settings = settings
        self._canvas.update()
        self.settings_changed.emit(settings)

    def _snapshot(self) -> SceneState:
        tracks = tuple(
            TrackState(row.kind, row.number, row.volume, tuple(
                ClipState.from_clip(clip) for clip in sorted(row.clips, key=lambda item: item.start)
            ))
            for row in self._rows if row not in self._temporary_rows
        )
        position = self._committed.position if self._canvas.recording else self._canvas.position
        return SceneState(position, tracks, self.project_settings)

    @property
    def dirty(self) -> bool:
        return replace(self._snapshot(), position=0) != self._saved_state

    def scene_document(self) -> SceneDocument:
        return SceneDocument(self._snapshot(), tuple(self._undo), tuple(self._redo))

    def mark_scene_saved(self) -> None:
        self._saved_state = replace(self._snapshot(), position=0)

    def open_scene(self, document: SceneDocument) -> None:
        self._cancel_jobs()
        self._clip_details.clear()
        self._undo, self._redo = list(document.undo), list(document.redo)
        self._restore(document.scene)
        self.mark_scene_saved()

    def _restore(self, state: SceneState) -> None:
        self.show_live()
        for row in self._rows:
            self._row_layout.removeWidget(row)
            row.hide()
            row.deleteLater()
        self._rows.clear()
        self._numbers = dict.fromkeys(TRACK_KINDS, 0)
        for track in state.tracks:
            row = self.add_track(track.kind, number=track.number, volume=track.volume, remember=False)
            if row is not None:
                for entry in track.clips:
                    clip = entry.make_clip()
                    row.clips.append(clip)
                    self._load_details(track.kind, clip)
        self._committed = state
        self._apply_settings(state.settings)
        self._media_changed()
        self._seek(state.position)
        self._follow_cursor()

    def _remember_edit(self) -> None:
        current = self._snapshot()
        if current != replace(self._committed, position=current.position):
            self._undo.append(self._committed)
            self._undo[:] = self._undo[-HISTORY_LIMIT:]
            self._redo.clear()
        self._committed = current
        self._update_actions()

    def undo(self) -> None:
        if self._editing_enabled and self._undo:
            self._redo.append(self._snapshot())
            self._restore(self._undo.pop())

    def redo(self) -> None:
        if self._editing_enabled and self._redo:
            self._undo.append(self._snapshot())
            self._restore(self._redo.pop())

    def _cancel_jobs(self, path: Path | None = None) -> None:
        for serial, (_, job) in list(self._jobs.items()):
            if path is None or job.path == path:
                self._jobs.pop(serial)
                job.cancel()

    def _media_changed(self) -> None:
        self._playback.pause()
        for row in self._rows:
            row.update_media()
        self._content.setMinimumHeight(RULER_HEIGHT + TRACK_HEIGHT * len(self._rows) + 16)
        self._canvas.update_extent()
        self._play.setEnabled(self._editing_enabled and self._duration() > 0)
        self._update_actions()
        if self._preview_enabled:
            self._request_preview()

    def _step(self, direction: int, grid: bool) -> None:
        if self._editing_enabled:
            position = step_position(
                self._canvas.position, self._videos(), direction, grid=grid, pulse=self.project_settings.grid,
            )
            self._seek(position)
            self._follow_cursor()

    def _seek(self, position: int) -> None:
        self._playback.pause()
        self._recording_play_from = None
        self._preview_enabled = True
        self._revision += 1
        self._preview_key = None
        self._set_position(position)

    def pause_playback(self) -> None:
        self._playback.pause()

    def toggle_playback(self) -> None:
        if self._playback.playing:
            self._playback.pause()
            return
        duration = self._duration()
        if not self._editing_enabled or duration == 0:
            return
        position = self._canvas.position
        if position >= duration:
            position = self._recording_play_from or 0
        self._seek(position if position < duration else 0)
        audio = [(clip, row.gain) for row in self._rows if row.kind == "audio" for clip in row.clips if not clip.problem]
        self._playback.play(self._canvas.position, duration, audio)

    def _playing_changed(self, playing: bool) -> None:
        self._play.setText("Пауза" if playing else "Воспроизвести")
        self.transport_changed.emit(playing, self._canvas.position)

    @Slot("qlonglong")
    def _playback_position(self, position: int) -> None:
        self._set_position(position)
        self._follow_cursor()
        self.transport_position.emit(position)

    def _set_position(self, position: int) -> None:
        self._canvas.position = position
        self._committed = replace(self._committed, position=position)
        if self._canvas.x_at(position) >= self._canvas.width() - 15:
            self._canvas.update_extent()
        else:
            self._canvas.update()
        self._time.setText(time_label(position))
        if self._preview_enabled:
            self._request_preview()

    def _follow_cursor(self, *, recording: bool = False) -> None:
        scrollbar = self._horizontal.horizontalScrollBar()
        x = self._canvas.x_at(self._canvas.position)
        width = self._horizontal.viewport().width()
        if recording:
            margin = min(100, width // 5)
            if x < scrollbar.value() or x >= scrollbar.value() + width - margin:
                scrollbar.setValue(max(0, x - width + margin))
        elif not scrollbar.value() <= x < scrollbar.value() + width:
            scrollbar.setValue(max(0, x - width // 4))

    def _request_preview(self) -> None:
        position = self._canvas.position
        active = next((clip for clip in self._videos() if clip.start <= position < clip.end), None)
        if active is None or not active.frame_times:
            self._time.setText(time_label(position))
            self._time.setToolTip("")
            if self._preview_key is not None:
                self._revision += 1
                self._preview_key = None
                self._preview.request(self._revision, None)
            self.preview_frame.emit(QImage())
            return
        source_time = active.source_start + position - active.start
        index = max(0, bisect_right(active.frame_times, source_time) - 1)
        self._time.setText(f"{time_label(position)} · кадр {index + 1}")
        self._time.setToolTip(f"Кадр {index + 1} · {active.path.name}")
        target = active.video_origin + active.frame_times[index]
        key = (active.path, target)
        if key != self._preview_key:
            if self._preview_key is None or self._preview_key[0] != active.path:
                self._revision += 1
                self.preview_frame.emit(QImage())
            self._preview_key = key
            self._preview.request(self._revision, active.path, target)

    @Slot(int, QImage)
    def _display_frame(self, revision: int, image: QImage) -> None:
        if self._preview_enabled and revision == self._revision:
            self.preview_frame.emit(image)

    @Slot(int, str)
    def _preview_failed(self, revision: int, error: str) -> None:
        if self._preview_enabled and revision == self._revision:
            self.playback_error.emit(error)

    @Slot(float)
    def set_live_audio_peak(self, peak: float | None) -> None:
        if peak is None:
            for row in self._rows:
                if row.kind == "audio":
                    row.set_live_peak(None)
        else:
            row = self._recording_row("audio")
            if row is not None:
                row.set_live_peak(peak)

    def _first_track(self, kind: TrackKind) -> TrackRow | None:
        return next((row for row in self._rows if row.kind == kind), None)

    def _recording_track(self, kind: TrackKind) -> TrackRow | None:
        empty = next((row for row in self._rows if row.kind == kind and not row.clips), None)
        return empty or self._first_track(kind)

    def _split_clip(self, row: TrackRow, clip: Clip, position: int) -> None:
        if row in self._rows and clip in row.clips:
            pieces = split_clip(clip, position)
            if pieces is not None:
                index = row.clips.index(clip)
                row.clips[index:index + 1] = pieces
                self._media_changed()
                self._remember_edit()

    def _remove_clip(self, row: TrackRow, clip: Clip) -> None:
        if row in self._rows and clip in row.clips:
            row.clips.remove(clip)
            self._media_changed()
            self._remember_edit()

    def _remove_track(self, row: TrackRow) -> None:
        paths = tuple(dict.fromkeys(clip.path for clip in row.clips))
        if paths:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("Удалить дорожку")
            dialog.setText("Исходные файлы дорожки\n" + "\n".join(path.name for path in paths))
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            if any(clip.path in paths for other in self._rows if other is not row for clip in other.clips):
                dialog.setInformativeText("Перемещение исходников в корзину снимет их фрагменты со всех дорожек.")
            only_track = dialog.addButton("Только дорожку", QMessageBox.ButtonRole.AcceptRole)
            trash = dialog.addButton("Дорожку и файлы в корзину", QMessageBox.ButtonRole.DestructiveRole)
            cancel = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel)
            dialog.setEscapeButton(cancel)
            dialog.exec()
            choice = dialog.clickedButton()
            if choice is trash and not self._trash_sources(paths):
                return
            if choice is not trash and choice is not only_track:
                return
        self._discard_row(row)
        self._media_changed()
        self._remember_edit()

    def _discard_row(self, row: TrackRow) -> None:
        self._rows.remove(row)
        self._row_layout.removeWidget(row)
        row.hide()
        row.deleteLater()

    def _trash_sources(self, paths: tuple[Path, ...]) -> bool:
        self._playback.pause()
        self._revision += 1
        self._preview_key = None
        self._preview.release(self._revision)
        failures = []
        trashed = set()
        for path in paths:
            self._cancel_jobs(path)
            file = QFile(str(path))
            if path.exists() and not file.moveToTrash():
                failures.append(f"{path.name}: {file.errorString()}")
            else:
                trashed.add(path)
            for key in tuple(self._clip_details):
                if key[1] == path:
                    self._clip_details.pop(key)
        for row in self._rows:
            row.clips[:] = [clip for clip in row.clips if clip.path not in trashed]
            for clip in row.clips:
                if clip.path in paths:
                    self._load_details(row.kind, clip)
        if failures:
            self._media_changed()
            self._remember_edit()
            QMessageBox.warning(
                self, "Удаление файлов", "Часть исходников осталась на диске.\n" + "\n".join(failures)
            )
            return False
        return True
