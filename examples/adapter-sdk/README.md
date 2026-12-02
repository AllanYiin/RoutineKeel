# 獨立文字 Adapter

此 wheel 將連續空白縮成一個空格。空白輸入回傳具名的 `input_rejected`，由底座轉譯成 `ADAPTER_INPUT_REJECTED`。實作只引用公開的 `routinekeel_contracts.adapter_sdk`。

從 RoutineKeel 原始碼根目錄建置，並安裝到要試做的 Runtime Python 環境。該環境須有 `routinekeel-contracts` 1.1 或更新相容版。

```sh
uv build --wheel --out-dir dist/sdk-example examples/adapter-sdk
uv pip install --python <Runtime Python> dist/sdk-example/routinekeel_example_adapter-1.0.0-py3-none-any.whl
```

用同一個 Python 在新本機目錄預覽資格。預覽列出候選、案例、可觀測權限及 `request_hash`。若同意當次範圍，將該指紋與自己的答覆帶回。同一個合成 Blueprint 會跑正例與空白輸入拒絕，通過才建置及安裝，最後執行一筆合成輸入。

```sh
<Runtime Python> examples/adapter-sdk/run_example.py --workspace <試做目錄>
<Runtime Python> examples/adapter-sdk/run_example.py --workspace <試做目錄> --scope-sha256 <request_hash> --operator-reply "同意此份本機試做"
```

預期輸出為 `{"result":"independent adapter"}`。試做會在指定目錄建立來源、安裝與 Run 資料。版本、資料埠、授權或案例不符時，可從預覽與資格報告查明原因。[公開契約](../../docs/specs/domain-packs.md#公開-adapter-sdk)
