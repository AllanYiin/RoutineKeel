"""Local n8n source review and recovery through the same WorkflowService as CLI/MCP."""

import queue
import threading
import tkinter as tk
from collections import defaultdict, deque
from tkinter import filedialog, ttk
from uuid import uuid4


def _ranks(nodes, edges):
    followers = defaultdict(list)
    incoming = dict.fromkeys(nodes, 0)
    for edge in edges:
        start, target = edge['from'], edge['to']
        followers[start].append(target)
        incoming[target] += 1
    pending = deque(node for node in nodes if not incoming[node])
    depths = dict.fromkeys(pending, 0)
    while pending:
        node = pending.popleft()
        for target in followers[node]:
            depths[target] = max(depths.get(target, 0), depths[node] + 1)
            incoming[target] -= 1
            if not incoming[target]:
                pending.append(target)
    return depths if not any(incoming.values()) else {}


def _draw(canvas, preview):
    canvas.delete('all')
    nodes, edges = preview['nodes'], preview['edges']
    if not preview['diagram']:
        canvas.create_text(15, 20, anchor='nw', text='請從「節點與連線」查看完整來源結構。')
        return
    refs = [item['source_node_id'] for item in nodes]
    depths = _ranks(refs, edges)
    if not depths:
        canvas.create_text(15, 20, anchor='nw', text='此來源有回跳。請從「節點與連線」查看原始出口。')
        return
    rows = defaultdict(list)
    for ref in refs:
        rows[depths[ref]].append(ref)
    # The same diagram contract uses a TD grid, blue task nodes, a terminal
    # capsule and a decision diamond. The table is the keyboard-readable view.
    width = max(640, max(map(len, rows.values())) * 176 + 32)
    positions = {
        ref: (width / 2 + (column - (len(row) - 1) / 2) * 176, 36 + rank * 78)
        for rank, row in rows.items() for column, ref in enumerate(row)
    }
    canvas.configure(scrollregion=(0, 0, width, max(rows) * 78 + 80))
    for edge in edges:
        x1, y1 = positions[edge['from']]
        x2, y2 = positions[edge['to']]
        canvas.create_line(x1, y1 + 21, x2, y2 - 21, arrow='last', width=2, fill='#475569')
        if edge['label']:
            canvas.create_text((x1 + x2) / 2, (y1 + y2) / 2, text=edge['label'], fill='#102a52')
    style = {'fill': '#dbeafe', 'outline': '#1d4ed8', 'width': 2}
    for node in nodes:
        x, y = positions[node['source_node_id']]
        if node['kind'] == 'decision':
            canvas.create_polygon(x - 76, y, x, y - 21, x + 76, y, x, y + 21, **style)
        elif node['kind'] == 'entry':
            canvas.create_oval(x - 76, y - 21, x + 76, y + 21, **style)
        else:
            canvas.create_rectangle(x - 76, y - 21, x + 76, y + 21, **style)
        canvas.create_text(x, y, text=node['label'], fill='#102a52')


class ImportPreview:
    def __init__(self, parent, model):
        self.model, self.report = model, None
        self.results = queue.Queue()
        self.window = tk.Toplevel(parent)
        self.window.title('n8n 來源校閱')
        self.window.geometry('740x550')
        self.window.transient(parent)
        form = ttk.Frame(self.window, padding=10)
        form.pack(fill='both', expand=True)
        controls = ttk.Frame(form)
        controls.pack(fill='x')
        self.choose = ttk.Button(controls, text='選擇 JSON', command=self._select)
        self.choose.pack(side='left')
        self.identity = ttk.Entry(controls)
        self.identity.pack(side='left', fill='x', expand=True, padx=8)
        self.reopen = ttk.Button(controls, text='查詢匯入識別碼', command=self._reopen)
        self.reopen.pack(side='left')
        self.status = ttk.Label(form, text='選擇工作區內的 n8n JSON，或查詢原匯入識別碼。', wraplength=690)
        self.status.pack(fill='x', pady=8)
        self.views = ttk.Notebook(form)
        self.views.pack(fill='both', expand=True)
        diagram = ttk.Frame(self.views)
        self.views.add(diagram, text='來源流程圖')
        self.canvas = tk.Canvas(diagram, background='#ffffff', highlightthickness=0)
        scroll_y = ttk.Scrollbar(diagram, orient='vertical', command=self.canvas.yview)
        scroll_x = ttk.Scrollbar(diagram, orient='horizontal', command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=scroll_x.set, yscrollcommand=scroll_y.set)
        scroll_x.pack(fill='x', side='bottom')
        scroll_y.pack(fill='y', side='right')
        self.canvas.pack(fill='both', expand=True)
        table = ttk.Frame(self.views)
        self.views.add(table, text='節點與連線')
        self.detail = tk.Text(table, state='disabled', wrap='word')
        scroll = ttk.Scrollbar(table, command=self.detail.yview)
        self.detail.configure(yscrollcommand=scroll.set)
        scroll.pack(fill='y', side='right')
        self.detail.pack(fill='both', expand=True)
        footer = ttk.Frame(form)
        footer.pack(fill='x', pady=(8, 0))
        self.action = ttk.Button(footer, text='開啟草案', command=self._apply, state='disabled')
        self.action.pack(side='right')
        self.copy = ttk.Button(footer, text='複製 Mermaid', command=self._copy, state='disabled')
        self.copy.pack(side='left')

    def _background(self, function, *args):
        for button in (self.choose, self.reopen, self.action):
            button.state(['disabled'])
        if self.report is None:
            self.copy.state(['disabled'])
            self.canvas.delete('all')
            self.detail.configure(state='normal')
            self.detail.delete('1.0', 'end')
            self.detail.configure(state='disabled')
        self.status.configure(text='正在讀取本機校閱…')

        def worker():
            try:
                self.results.put((function(*args), None))
            except Exception as exc:  # noqa: BLE001 -- show worker failures on the Tk thread
                self.results.put((None, str(exc)))

        threading.Thread(target=worker, name='ui-n8n-review', daemon=True).start()
        self.window.after(30, self._finish)

    def _select(self):
        selected = filedialog.askopenfilename(parent=self.window, initialdir=self.model.project_path,
                                              title='選取 n8n 工作流', filetypes=[('n8n JSON', '*.json')])
        if selected:
            self.report = None
            self._background(self.model.preview_n8n, selected, uuid4().hex)

    def _reopen(self):
        value = self.identity.get().strip()
        if value:
            self.report = None
            self._background(self.model.source_import, value)

    def _apply(self):
        if self.report is not None:
            self._background(self.model.open_n8n_draft, self.report, 'desktop-' + self.report['import_id'])

    def _copy(self):
        if self.report and (mermaid := self.report['redacted_preview']['diagram']):
            self.window.clipboard_clear()
            self.window.clipboard_append(mermaid)

    def _finish(self):
        try:
            report, error = self.results.get_nowait()
        except queue.Empty:
            self.window.after(30, self._finish)
            return
        self.choose.state(['!disabled'])
        self.reopen.state(['!disabled'])
        if error:
            self.status.configure(text=error)
            self.action.state(['!disabled'] if self.report and 'work_id' not in self.report else ['disabled'])
            return
        self.report = report
        self.identity.delete(0, 'end')
        self.identity.insert(0, report['import_id'])
        messages = {'blocked': '來源有阻礙，可開啟草案修訂。', 'review_required': '來源結構已遮蔽，可開啟草案校閱。',
                    'cancelled': '此匯入已取消。'}
        message = messages[report['status']]
        if work_id := report.get('work_id'):
            message += f' 設計工作 {work_id}，版次 {report["design_revision"]}。'
        self.status.configure(text=message)
        self.action.state(['disabled'] if work_id or report['status'] == 'cancelled' else ['!disabled'])
        diagram = report['redacted_preview']
        self.copy.state(['!disabled'] if diagram['diagram'] else ['disabled'])
        _draw(self.canvas, diagram)
        names = {node['source_node_id']: f'{node["label"]}（{node["source_pointer"]}）' for node in diagram['nodes']}
        rows = list(names.values()) + ['']
        rows += [f"{names[edge['from']]} → {names[edge['to']]}（出口 {edge['source_output']} {edge['label']}）"
                 for edge in diagram['edges']]
        if report['issue_count']:
            rows += ['', f'需要處理 {report["issue_count"]} 個問題。']
            rows.extend(f"{item['source_pointer']} · {item['code']} · {item['next_action']}" for item in report['issues'])
        self.detail.configure(state='normal')
        self.detail.delete('1.0', 'end')
        self.detail.insert('1.0', '\n'.join(rows))
        self.detail.configure(state='disabled')
