# 港股每日風險表 (HK Risk Table)

純 Python 規則驅動之每日港股風險檢查表，透過本機唯讀 Futu CLI (`futu -f json`) 擷取數據，自動產生靜態手機版網頁並發佈至 GitHub Pages (`/docs`)。日常運作不使用任何 AI。

## 目錄結構

- `config/holdings.json`：持股清單（已列入 `.gitignore`），格式：`{"holdings":[{"code":"HK.00006"}]}`
- `config/thresholds.json`：風險閾值設定（已列入 `.gitignore`）
- `config.example/`：設定範本
- `scripts/`：Python 更新、風險計算、安全掃描與 Git 發佈腳本
- `docs/`：GitHub Pages 唯一發佈資料夾，僅包含 `index.html` 與 `data.json`
- `logs/`：每日執行日誌（已列入 `.gitignore`）

## 手動測試指令

```powershell
# 1. 執行單元測試
python -m unittest scripts/test_risk_table.py

# 2. 僅產生 docs/data.json 與安全掃描（不執行 git push）
python scripts/update_risk_table.py --no-push

# 3. 完整執行（含安全掃描 + git add docs + commit + push）
python scripts/update_risk_table.py
```
