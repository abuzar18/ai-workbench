---
name: product-comparison
description: Compare products and write a buying guide with real local prices - laptops, phones, GPUs, mice, headphones, under a budget, in Pakistan or anywhere. Use for "best ... under", "compare", "konsa lun", "buying guide", "price in Pakistan".
---
# Product comparison / buying guide

## Method
1. Budget, country, use case from the task (assume sensibly; Pakistan + PKR if the user is local).
2. `research("best <product> under <budget> <country> price specs")` for candidates.
3. Real prices/specs from shop listings: `extract_data(url, fields=["name","price", <2-4 key specs>], many=true,
   save_csv="exports/<product>_prices.csv")` on 1-3 local shops (Daraz, local computer stores) or official spec pages.
4. Pick 3 (best value, best overall within budget, cheapest decent), each with: price + shop + date seen, the key specs,
   1-2 pros, 1 con, who it is for.
5. Table first, then the recommendation by use case ("gaming: ..., office: ...").

## Rules
- Every price and spec has a source; missing ones say "not found" - never fill from memory.
- Prices change: say where and when they were seen and advise checking before buying.
- Save the guide when asked (`write_file("exports/<product>_guide.md")`), in the user's language.
