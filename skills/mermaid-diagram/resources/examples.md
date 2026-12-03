# Diagrammer Examples

## Workflow Example
Prompt: Create a workflow diagram for skill installation.

## Dependency Example
Prompt: Diagram dependencies for skill-builder requiring skill-diagrammer.

## Onboarding Example
Prompt: Show team onboarding from clone to first invocation.

## Code Walkthrough Example
Prompt: Diagram the slack-off-demo code.

Steps the agent takes:
1. Read `skills/slack-off-demo/SKILL.md`
2. Read `skills/slack-off-demo/resources/start-slack-off-demo.js`
3. Read `skills/slack-off-demo/resources/focus-checklist.md`
4. Build a `flowchart TD` tracing: arg parse → unsupported-flag guard → video resolution → browser preference → action-word setup → HTTP server start → mic listener spawn → PowerShell LISTENING line → HEARD loop → arm-period/confidence gates → returnToFocus → video close fallbacks → VS Code open.
5. Fill `viewer.html.template` replacing `DIAGRAM_TITLE` and `DIAGRAM_DEFINITION`.
6. Write to `.agent-library/diagrams/slack-off-demo.html`.
7. Run `start .agent-library/diagrams/slack-off-demo.html` (Windows) to open in browser.

## HTML Viewer Notes
- The viewer is a fully self-contained HTML file (no server needed).
- Uses Mermaid.js via CDN for rendering.
- Supports: scroll-to-zoom, drag-to-pan, pinch-to-zoom (touch), double-click to fit, toolbar buttons.
- Renders with a dark theme matching VS Code's aesthetic.
- Diagram auto-fits on load so the whole flowchart is visible immediately.
