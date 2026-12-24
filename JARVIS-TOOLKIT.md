# Shared JARVIS and Freefall toolkit

Freefall is a mode of JARVIS. Both modes use the same tool registry and existing shared inference server. There is no additional model or browser instance for these tools.

## Capability map

| Area | Preferred tools |
| --- | --- |
| Windows and existing applications | desktop_windows, open_target |
| Browser navigation and tab reuse | browser_tabs, open_url, desktop_windows |
| Fast screen understanding | desktop_query, desktop_read_text, desktop_wait |
| Accessible controls | desktop_control (invoke, select, toggle, check, uncheck, expand, collapse, focus) |
| Accessible forms | desktop_fill_field, desktop_fill_fields |
| Visual-only apps and canvas | desktop_look, desktop_inspect, desktop_action (including double click, right click and drag) |
| Public research | web_search, web_search_many, web_fetch, web_links |
| Local documents, logs and directories | list_files, find_files, read_file, read_files, file_info, search |
| Tables and local file organization | table_preview, workspace_mkdir, workspace_copy |
| Coding and running scripts | inspect_api, locate, write_file, edit_file, write_files, run_project, run_command, run_powershell, verify |
| User-defined tools | list_workspace_tools, run_workspace_tool |
| Systems and Git | system_info, runtime_inventory, system_inventory, find_installed, git_status, git_history, workspace_diff |
| Connected services | email_status, send_email, reply_email, mcp_list, mcp_call (configured accounts only) |
| Computation, memory, reports | calculate, recall, note, show_visual, set_plan, delegate_research |

The model sees relevant tools first. Use list_capabilities to discover available names and enable_tool_group to expose a specific tool or a group without loading every schema at once. This keeps the shared Qwen context smaller. The enabled capabilities still depend on the session permissions and configured services.

For an active desktop task, use a semantic query or accessible text before requesting a screenshot. Use an exact unique control, act, monitor the result, and continue. Batch up to twelve named fields on one page with readback for each. Batch filling never submits a form. For dynamic controls, use desktop_wait. If the application does not expose useful accessibility data, fall back to the existing visual and coordinate tools. New tabs are not created repeatedly.

The tool worker is cancellable for semantic operations. Workspace copies cannot overwrite existing files or operate outside workspace scope. Browser link extraction returns actual linked URLs, not guessed ones. Desktop tools cannot guarantee that every application supports accessibility patterns, and connected services must be configured before their capabilities appear.

## Verification

Run the staged checks in VERIFICATION.md. The test_jarvis_toolkit suite exercises tool registration and discovery, permission boundaries, Windows accessibility patterns using fixtures, verified form filling, cancellation, file copies, table reads, link extraction and a simulated model action/monitor loop. The real Windows desktop and model require an interactive local verification session.
