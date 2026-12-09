---
name: zhanfu-store-registry
description: Maintain and use the user's persistent ZhanFu browser store registry, including environment names, browser IDs, platforms, store remarks, detecting newly opened stores, counting stores, and resolving named or platform-based store groups for later skill operations. Use when the user says “记录新店铺”, asks for ZhanFu environment IDs, remarks, or recorded-store counts, or refers to previously recorded stores as a batch. Do not treat registration as authorization to open stores or perform business actions.
---

# ⭐ [店铺] 站斧登记

Use [references/stores.json](references/stores.json) as the canonical persistent registry. Read it before answering store-list, store-count, ID lookup, or recorded-store batch requests.

## Register newly opened stores

When the user asks to record a new store:

1. Run `scripts/detect_open_stores.ps1`. It reads visible ZhanFu browser windows and returns only environment name, `browser_id`, and inferred platform. It does not click, type, navigate, or expose other process arguments.
2. Compare detected entries with `references/stores.json` using `environment_id` as the primary identity and `environment_name` as a consistency check.
3. Append genuinely new entries with `status: "confirmed"` and the current local date in `confirmed_at`. Preserve existing entries and their order.
4. If one ID maps to a different name, or one name maps to a different ID, do not overwrite either value. Report the conflict and ask the user before changing the registry.
5. Update `updated_at`, validate that environment IDs are digit strings, and report the new entries plus the updated total and platform breakdown.

Platform inference conventions are `-SP-` → `Shopee`, `-TK-` → `TikTok Shop`, and `-LZD-` → `Lazada`. The known custom environment `*-TK-广告` is `TikTok Ads`, not a TikTok Shop store. Preserve an existing explicit platform if a name does not match these conventions.

## Refresh store remarks

When the user asks to add or refresh remarks, read the ZhanFu Store Management page through Windows accessibility without clicking or typing. Match rows to the registry by exact `environment_name`, read the table's `备注` cell, and store its displayed text in `remark`. Preserve `-` exactly to represent an empty remark. Never substitute the login user, group, sorting value, or other columns for the remark. Do not add a page-only environment to the canonical registry until its `environment_id` has been confirmed. Report registered names missing from the page and page names missing from the registry separately.

## Resolve store groups

- “已记录店铺”, “全部店铺”, or “这批店铺” means every entry in the registry unless the surrounding request narrows the scope.
- “所有 TikTok/Shopee/Lazada 店铺” filters by the exact `platform` field.
- Exact environment names select exact records.
- A partial name such as `ExampleShop` may match more than one platform. If the requested action would mutate data or an exact platform cannot be inferred, ask which matching environment(s) the user means.
- Return or pass both `environment_name` and `environment_id` to downstream work so results can be verified per store.

## Use with other skills

The registry supplies target identity only. It does not authorize launching a browser, clicking the UI, publishing, editing listings, or any other business action. Follow the invoked skill's own scope and step boundaries independently for every selected store. For batch work, keep per-store results and failures separate; do not reuse one store's session, files, or identifiers for another.

Prefer API or file-based execution when the applicable skill supports it. Only control ZhanFu or a browser when the user explicitly asks for an operation that requires it.
