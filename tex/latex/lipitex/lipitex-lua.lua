-- lipitex-lua.lua
-- LuaLaTeX runtime helpers for LipiTeX:
--   * Missing-glyph tracking with Unicode codepoint & script attribution
--   * Optional Tibetan tsheg (U+0F0B) / shad (U+0F0D) line-break hints
--   * Tangut / multilingual diagnostics

local M = {}

local script_ranges = {
  { 0x0900, 0x097F, "Devanagari (Sanskrit)" },
  { 0x0F00, 0x0FFF, "Tibetan" },
  { 0x17000, 0x187FF, "Tangut" },
  { 0x18800, 0x18AFF, "Tangut Components" },
  { 0x18D00, 0x18D7F, "Tangut Supplement" },
  { 0x0400, 0x04FF, "Cyrillic (Russian)" },
  { 0x0250, 0x02AF, "IPA Extensions" },
  { 0x1D00, 0x1DBF, "Phonetic Extensions" },
  { 0x1E00, 0x1EFF, "Latin Extended Additional (IAST)" },
  { 0x4E00, 0x9FFF, "CJK Unified Ideographs" },
  { 0x3400, 0x4DBF, "CJK Extension A" },
  { 0x20000, 0x2A6DF, "CJK Extension B" },
}

function M.classify_codepoint(cp)
  for _, entry in ipairs(script_ranges) do
    if cp >= entry[1] and cp <= entry[2] then
      return entry[3]
    end
  end
  return "Other"
end

function M.insert_tibetan_breaks(head)
  local GLYPH = node.id("glyph")
  local PENALTY = node.id("penalty")
  local n = head
  while n do
    local next_n = n.next
    if n.id == GLYPH then
      local ch = n.char
      -- Allow line breaks after Tibetan tsheg (U+0F0B) or shad (U+0F0D)
      if ch == 0x0F0B or ch == 0x0F0D then
        local p = node.new(PENALTY)
        p.penalty = (ch == 0x0F0D) and 20 or 50
        head = node.insert_after(head, n, p)
      end
    end
    n = next_n
  end
  return head
end

function M.enable_tibetan_linebreaks()
  if luatexbase and luatexbase.add_to_callback then
    luatexbase.add_to_callback(
      "pre_linebreak_filter",
      M.insert_tibetan_breaks,
      "lipitex.tibetan_linebreaks"
    )
  end
end

function M.log_info(msg)
  texio.write_nl("log", "[LipiTeX] " .. tostring(msg))
end

return M
