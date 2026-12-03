/** Static builds disable the runtime at compile time (vite.config.ts).
 * Before this notice, the workbench silently removed every run/sign control and
 * reported a failed /live request as "start the runtime", which misattributed a
 * build-time limitation to the user. This only discloses the mode; it changes
 * no state, no gate and no command.
 */
export function StaticModeNotice() {
  if (!__STATIC_ONLY__) return null;
  return (
    <div className="static-mode-notice" role="status">
      <strong>静态演示</strong>
      <span>
        回放已记录的会话与样例。新运行请使用本地工作台，人工签核与正式导出使用 CLI。
      </span>
    </div>
  );
}
