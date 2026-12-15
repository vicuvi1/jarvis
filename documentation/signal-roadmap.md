# Signal desktop roadmap

This extends [the workspace plan](02-workspace-ui.md). Keep the fullscreen stage as the default, preserve all 46 poses and the existing voice controls, and add no interface audio. Each phase should be usable on its own. Review the result before starting the next phase.

| Phase | Deliverable | Ready for review when |
| --- | --- | --- |
| 1. Motion and live status | Drive the ring and caption from the same active step. Distinguish listening, research, coding, verification, approval and completion. | A real work event changes the pose without reading rendered cards. Still mode updates labels. Approval takes priority. Clearing or switching chats clears stale activity. |
| 2. Adaptive layouts | Add a draggable divider, reversible panes and saved sizes. Connect Presence, Conversation, Workspace, Mini and Ambient views to the same session. | A draft, attachments and scroll position survive switching modes. Compact layouts keep pending decisions reachable. |
| 3. Live work | Expand steps into details and sources. Add a task switcher for concurrent jobs and separate waiting, queued and running work. | Each visible step links to its own job. Stopping one job leaves the others alone. Progress uses reported counts only. |
| 4. Interactive results | Start with editable document and email drafts, then research comparisons, code diffs, calendars and image galleries. | Edits survive navigation. Sending, applying changes and scheduling use the existing approval flow and show the final payload. |
| 5. Appearance | Add intensity, speed, ring geometry, density and saved appearance presets to the existing controls. | Changes preview instantly, restore after restart and reset cleanly. System reduced motion takes precedence. |
| 6. Transitions | Coordinate the core and panels during launch, layout changes and return to Mini. | Transitions can be interrupted and never block input. Measure idle rendering and fall back on slower devices. |
| 7. Command palette | Search conversations, views, files and authorized actions from the keyboard. Check shortcut conflicts before assigning Ctrl + Space. | Keyboard navigation, escape and focus return work. Private content stays private and commands follow normal permissions. |

## Phase 1 review sequence

1. In Presence, listen and start a request. Check the input envelope, the text label and the transition into work.
2. Run research, coding and verification steps in one job. Select the caption to reveal the matching card. Repeat a snapshot and confirm it does not restart the motion.
3. Request approval, shrink the window and verify both choices are reachable. Dismiss, then complete the job. Compare a failed job and confirm it never shows a success pulse.
4. Repeat with Still and reduced motion. Switch to private chat and check that previous task titles disappear.
