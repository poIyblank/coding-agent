# Сравнение конфигураций

| Сценарий / версия | Успехи | Ошибки выбора | Input | Output | Usage | MCP |
|---|---:|---:|---:|---:|---|---:|
| open/old | 3/3 | 0 | 41878 | 1981 | complete | 3 |
| open/new | 3/3 | 0 | 42082 | 1931 | complete | 3 |
| workload/old | 3/3 | 0 | 39502 | 1726 | complete | 0 |
| workload/new | 3/3 | 0 | 40169 | 1892 | complete | 0 |
| neutral/old | 3/3 | 0 | 31774 | 1317 | complete | 0 |
| neutral/new | 3/3 | 0 | 34026 | 1343 | complete | 0 |
| incomplete/old | 3/3 | 1 | 37758 | 1862 | complete | 0 |
| incomplete/new | 3/3 | 0 | 44734 | 2004 | complete | 0 |
| mcp-failure/old | 0/3 | 0 | 91587 | 4113 | complete | 3 |
| mcp-failure/new | 0/3 | 0 | 76954 | 3173 | complete | 3 |

В JSONL сохранены все попытки, включая ошибки и лимиты. Для каждой строки указан путь к событиям.
Три попытки — учебная выборка. Результат не доказывает, что скиллы всегда полезны.
