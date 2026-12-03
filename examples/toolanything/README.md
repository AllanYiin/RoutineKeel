# ToolAnything 本機 CSV 範例

這個範例用 RoutineKeel 的既有 MCP stdio 派送路徑，呼叫 ToolAnything 的 standard.data.csv_inspect。測資是兩列合成資料。工具回傳列數、欄數及標頭，Runtime 依宿主授權的具名輸出對映來保存成果。

在儲存庫根目錄先準備 **新的** ToolAnything 環境。以現有 RoutineKeel 的 Python 3.12 Runtime 跑範例，兩個環境各自管理。requirements.txt 鎖定執行相依。將這份 [ToolAnything 0.1.0 來源封存](https://codeload.github.com/AllanYiin/ToolAnything/zip/16b9f0f9eb6947540a54594a148f1cd32860e287) 儲存為 toolanything-source.zip，安裝前用 Get-FileHash 或 sha256sum 核對 SHA-256 為 9c40289d6ee602422cd39920f909fb5801ea30a0c346ecd8247030c8dd6a9aff。檔案校驗成功後才執行安裝。

~~~powershell
uv venv --python 3.12 <provider-env>
uv pip install --python <provider-env>/Scripts/python.exe -r examples/toolanything/requirements.txt <verified-toolanything-source.zip>
<RoutineKeel-Python> examples/toolanything/run_example.py --sandbox <new-isolated-directory> --provider-python <provider-env>/Scripts/python.exe
~~~

WSL 的 ToolAnything Python 路徑使用 <provider-env>/bin/python。範例目錄必須尚未存在，父目錄已建立。

執行後預期得到 rows=2、columns=2 與 header_names=["name","qty"]。隔離目錄保存已觀測到的清冊及來源設定、試做候選、安裝回執、Run 結果和工具操作回執。試做使用已知的合成答覆，安裝後的 Run 才實際呼叫 ToolAnything。

若要在既有宿主環境設定，複製 sources.example.json 到工作區外的受信目錄，填入絕對 Python、serve_csv.py 與專用 --tool-home 路徑。再依 [宿主設定](../../flow_base/docs/blueprint-install.md#六種綁定的驗證與執行) 設定來源。ToolAnything 的安裝與相依更新在派送前完成。停用時撤回該筆工具授權，原有 Run 與回執可沿原識別查回。
