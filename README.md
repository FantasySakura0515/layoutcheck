# layoutcheck

找出 `.odp` 簡報和 `.odt` 文件裡跑版的文字:哪一頁、哪段字、從哪一邊凸出去多少、壓到了誰。

它不估算。它讓 LibreOffice 把文件實際排一次版,讀回每一行字真正落在哪裡,再跟文件自己宣告的框比對。所以字型被替換、斷行跟預期不同、自動縮放沒生效,這些估算會猜錯的情況它都看得到。

適合放在「程式或 AI 產生文件」的流程最後一關:產出之後跑一次,有跑版就把報告丟回去修。

## 安裝

```bash
pip install layoutcheck
```

另外需要裝好 [LibreOffice](https://www.libreoffice.org/)。它只在背景當排版引擎,不會開視窗,也不會動到你平常用的 LibreOffice 設定。

## 命令列

```bash
layoutcheck deck.odp
```

```
deck.odp: 發現 2 處跑版
  - 第 2 頁「這一段文字會被塞到放不下為止。這…」文字超出框的下緣 3.41 cm,壓到「重點整理」
  - 第 5 頁「2026 年度營運成果報告」文字延伸到頁面右緣外,超出的部分會被裁掉
```

| 選項 | 作用 |
|---|---|
| `--json` | 輸出 JSON,給程式或 agent 讀 |
| `--png DIR` | 順便把每一頁存成 PNG |
| `--soffice PATH` | 指定 LibreOffice 執行檔(預設自動尋找) |

結束代碼:`0` 沒有跑版,`1` 有跑版,`2` 無法判定(找不到 LibreOffice、轉檔失敗、不支援的檔案類型)。無法判定不會被當成通過。

## 在 Python 裡用

```python
from layoutcheck import check_layout

report = check_layout("deck.odp")

report.status      # "ok" / "overflow" / "unavailable" / "unsupported"
report.message     # 一句話的結論

for finding in report.findings:
    finding.page           # 第幾頁(從 1 開始)
    finding.kind           # "frame" 超出文字框 / "page" 超出頁面 / "margin" 超出右邊界
    finding.excerpt        # 那段文字的開頭
    finding.edge           # "top" / "bottom" / "left" / "right"
    finding.overshoot_cm   # 凸出多少公分
    finding.collides_with  # 壓到的另一段文字(沒有就是空字串)
    finding.describe()     # 一句人看得懂的描述
```

`check_layout` 不會丟例外,任何問題都寫在 `report.status` 和 `report.message` 裡。

如果你本來就要把文件轉成 PDF,可以用 `check_layout_pdf(path, pdf)` 直接比對,省掉一次排版。要頁面圖片的話有 `render_pages(path, out_dir)`。

## 檢查什麼

| 檔案 | 檢查內容 |
|---|---|
| `.odp` | 每一行字對回它所屬的文字框,凸出框或凸出投影片就回報;壓到別的文字會指名 |
| `.odt` | 文字會自動換頁,所以只看超出右邊界(表格太寬、斷不開的長字串)和超出頁面 |
| `.ods` | 試算表沒有固定版面,回報 `unsupported` |

頁碼、母片裝飾這類對不到任何文字框的字會略過,不亂猜。

## 檢查別人給的檔案

文件可以連到自己以外的東西(本機檔案、網址、其他程式的資料),LibreOffice 排版時會照著去讀。所以實際交給 LibreOffice 的是一份副本:只保留指向文件內部的連結,其餘拿掉。不是 ODF 的檔案會被拒絕,不管副檔名寫什麼。

這擋的是已知的對外管道,不是沙箱。要在放有機密的機器上大量處理來路不明的檔案,請另外限制這個程序的網路和檔案存取。

## 目前的限制

- 只支援 ODF 格式。`.pptx`、`.docx` 還不支援。
- 只看文字。圖片或圖形超出頁面不在檢查範圍。
- 報告的文字是繁體中文;要自己組訊息的話用 `finding` 上的欄位或 `--json`。

## 來源

從 [ODForge](https://github.com/FantasySakura0515/ODForge) 拆出來的元件。MIT 授權。
