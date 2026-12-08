// Input/output for the C++ replay (mirror of wp2/tools/vbb_io.py, JSONL stream only).
//
// Stream: vbb_updates.jsonl, one flat JSON object per line with keys ID, TS, UPDATE_TS, BATCH, STATE,
// LON, LAT, DELAY_S (case-insensitive, any order; unknown keys with scalar values are ignored).
// Integer fields must be integer literals; DELAY_S may be null. Blank lines are skipped.
// Anything else is an error: formats are not guessed.
#pragma once

#include <array>
#include <cctype>
#include <charconv>
#include <filesystem>
#include <fstream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#include "replayer.hpp"

namespace wp2 {

inline const char* MATCHES_HEADER =
    "batch:UINT64:NOT_NULLABLE,ts:UINT64:NOT_NULLABLE,rect:VARSIZED:NOT_NULLABLE,"
    "id:UINT64:NOT_NULLABLE,late:BOOLEAN:NOT_NULLABLE";
inline const char* COUNTS_HEADER =
    "batch:UINT64:NOT_NULLABLE,ts:UINT64:NOT_NULLABLE,rect:VARSIZED:NOT_NULLABLE,"
    "vehicles:UINT64:NOT_NULLABLE,late:UINT64:NOT_NULLABLE";

inline std::string read_file(const std::string& path) {
    std::ifstream f(path, std::ios::binary);
    if (!f) throw std::runtime_error("cannot open " + path);
    std::ostringstream s;
    s << f.rdbuf();
    return s.str();
}

class JsonlRowParser {
public:
    JsonlRowParser(std::string_view line, std::string_view where) : p_(line.data()), end_(line.data() + line.size()), where_(where) {}

    Row parse() {
        enum { ID, TS, UPDATE_TS, BATCH, STATE, LON, LAT, DELAY_S, N };
        static constexpr std::array<std::string_view, N> keys = {"ID", "TS", "UPDATE_TS", "BATCH", "STATE", "LON", "LAT", "DELAY_S"};
        std::array<bool, N> seen{};
        Row row;
        ws();
        expect('{');
        ws();
        if (peek() == '}') fail("empty object");
        for (;;) {
            ws();
            std::string key = string();
            for (char& c : key) c = static_cast<char>(std::toupper(static_cast<unsigned char>(c)));
            ws();
            expect(':');
            ws();
            int k = N;
            for (int i = 0; i < N; ++i)
                if (key == keys[i]) k = i;
            if (k != N) {
                if (seen[k]) fail("duplicate key " + key);
                seen[k] = true;
            }
            switch (k) {
                case ID: row.id = unsigned_int(key); break;
                case TS: row.ts = unsigned_int(key); break;
                case UPDATE_TS: row.update_ts = unsigned_int(key); break;
                case BATCH: row.batch = unsigned_int(key); break;
                case STATE: row.state = unsigned_int(key); break;
                case LON: row.lon = number(key); break;
                case LAT: row.lat = number(key); break;
                case DELAY_S:
                    if (literal("null")) {
                        row.has_delay = false;
                    } else {
                        row.has_delay = true;
                        row.delay_s = signed_int(key);
                    }
                    break;
                default: skip_scalar(); break;
            }
            ws();
            if (peek() == ',') {
                ++p_;
                continue;
            }
            expect('}');
            break;
        }
        ws();
        if (p_ != end_) fail("trailing characters");
        for (int i = 0; i < N; ++i)
            if (!seen[i]) fail("missing key " + std::string(keys[i]));
        return row;
    }

private:
    [[noreturn]] void fail(const std::string& msg) const { throw std::runtime_error(std::string(where_) + ": " + msg); }
    char peek() const { return p_ < end_ ? *p_ : '\0'; }
    void ws() {
        while (p_ < end_ && (*p_ == ' ' || *p_ == '\t' || *p_ == '\r')) ++p_;
    }
    void expect(char c) {
        if (peek() != c) fail(std::string("expected '") + c + "'");
        ++p_;
    }
    bool literal(std::string_view word) {
        if (static_cast<std::size_t>(end_ - p_) >= word.size() && std::string_view(p_, word.size()) == word) {
            p_ += word.size();
            return true;
        }
        return false;
    }
    std::string string() {
        expect('"');
        const char* start = p_;
        while (p_ < end_ && *p_ != '"') {
            if (*p_ == '\\') fail("escape sequences are not supported");
            ++p_;
        }
        if (p_ == end_) fail("unterminated string");
        std::string s(start, p_);
        ++p_;
        return s;
    }
    std::string_view token() {
        const char* start = p_;
        while (p_ < end_ && (std::isdigit(static_cast<unsigned char>(*p_)) || *p_ == '-' || *p_ == '+' || *p_ == '.' || *p_ == 'e' || *p_ == 'E')) ++p_;
        if (start == p_) fail("expected a number");
        return {start, static_cast<std::size_t>(p_ - start)};
    }
    std::uint64_t unsigned_int(const std::string& key) {
        std::string_view t = token();
        std::uint64_t v = 0;
        auto [ptr, ec] = std::from_chars(t.data(), t.data() + t.size(), v);
        if (ec != std::errc() || ptr != t.data() + t.size()) fail(key + " is not an unsigned integer: " + std::string(t));
        return v;
    }
    std::int64_t signed_int(const std::string& key) {
        std::string_view t = token();
        std::int64_t v = 0;
        auto [ptr, ec] = std::from_chars(t.data(), t.data() + t.size(), v);
        if (ec != std::errc() || ptr != t.data() + t.size()) fail(key + " is not an integer: " + std::string(t));
        return v;
    }
    double number(const std::string& key) {
        std::string_view t = token();
        double v = 0;
        auto [ptr, ec] = std::from_chars(t.data(), t.data() + t.size(), v);  // correctly rounded, like Python
        if (ec != std::errc() || ptr != t.data() + t.size()) fail(key + " is not a number: " + std::string(t));
        return v;
    }
    void skip_scalar() {
        if (peek() == '"') {
            string();
        } else if (!literal("null") && !literal("true") && !literal("false")) {
            token();
        }
    }

    const char* p_;
    const char* end_;
    std::string_view where_;
};

inline std::vector<Row> read_jsonl(const std::string& path) {
    std::string text = read_file(path);
    std::vector<Row> rows;
    std::size_t start = 0, line_no = 0;
    while (start < text.size()) {
        std::size_t nl = text.find('\n', start);
        if (nl == std::string::npos) nl = text.size();
        std::string_view line(text.data() + start, nl - start);
        ++line_no;
        if (line.find_first_not_of(" \t\r") != std::string_view::npos) {
            std::string where = path + ":" + std::to_string(line_no);
            rows.push_back(JsonlRowParser(line, where).parse());
        }
        start = nl + 1;
    }
    return rows;
}

inline std::vector<std::string_view> split_csv_line(std::string_view line) {
    if (!line.empty() && line.back() == '\r') line.remove_suffix(1);
    if (line.find('"') != std::string_view::npos) throw std::runtime_error("quoted CSV fields are not supported");
    std::vector<std::string_view> cells;
    std::size_t start = 0;
    for (;;) {
        std::size_t comma = line.find(',', start);
        cells.push_back(line.substr(start, comma == std::string_view::npos ? std::string_view::npos : comma - start));
        if (comma == std::string_view::npos) break;
        start = comma + 1;
    }
    return cells;
}

// rectangles.csv: typed header with columns rect, west, east, south, north (any order).
inline std::vector<Rect> read_rectangles(const std::string& path) {
    std::string text = read_file(path);
    std::vector<std::string_view> lines;
    std::size_t start = 0;
    while (start < text.size()) {
        std::size_t nl = text.find('\n', start);
        if (nl == std::string::npos) nl = text.size();
        std::string_view line(text.data() + start, nl - start);
        if (line.find_first_not_of(" \t\r") != std::string_view::npos) lines.push_back(line);
        start = nl + 1;
    }
    if (lines.empty()) throw std::runtime_error(path + ": empty file");
    std::vector<std::string_view> header = split_csv_line(lines[0]);
    const std::array<std::string_view, 5> names = {"rect", "west", "east", "south", "north"};
    std::array<std::size_t, 5> col{};
    for (std::size_t n = 0; n < names.size(); ++n) {
        bool found = false;
        for (std::size_t c = 0; c < header.size(); ++c) {
            std::string_view h = header[c].substr(0, header[c].find(':'));
            if (h == names[n]) {
                col[n] = c;
                found = true;
            }
        }
        if (!found) throw std::runtime_error(path + ": missing column " + std::string(names[n]));
    }
    std::vector<Rect> rects;
    for (std::size_t i = 1; i < lines.size(); ++i) {
        std::vector<std::string_view> cells = split_csv_line(lines[i]);
        if (cells.size() != header.size()) throw std::runtime_error(path + ": wrong number of columns in line " + std::to_string(i + 1));
        double v[4];
        for (int k = 0; k < 4; ++k) {
            std::string_view t = cells[col[k + 1]];
            auto [ptr, ec] = std::from_chars(t.data(), t.data() + t.size(), v[k]);
            if (ec != std::errc() || ptr != t.data() + t.size()) throw std::runtime_error(path + ": bad number '" + std::string(t) + "'");
        }
        rects.push_back({std::string(cells[col[0]]), v[0], v[1], v[2], v[3]});
    }
    return rects;
}

// Same format as data/<D>/reference_*.csv: typed header, CRLF line endings, rows in replay order
// (batch, rectangle order, id when boundaries are non-decreasing).
inline void write_matches(const std::string& path, const std::vector<Rect>& rects, const std::vector<Match>& matches) {
    std::ofstream f(path, std::ios::binary);
    if (!f) throw std::runtime_error("cannot write " + path);
    f << MATCHES_HEADER << "\r\n";
    for (const Match& m : matches)
        f << m.batch << ',' << m.ts << ',' << rects[m.rect].name << ',' << m.id << ',' << (m.late ? "true" : "false") << "\r\n";
    if (!f) throw std::runtime_error("error writing " + path);
}

inline void write_counts(const std::string& path, const std::vector<Rect>& rects, const std::vector<Count>& counts) {
    std::ofstream f(path, std::ios::binary);
    if (!f) throw std::runtime_error("cannot write " + path);
    f << COUNTS_HEADER << "\r\n";
    for (const Count& c : counts)
        f << c.batch << ',' << c.ts << ',' << rects[c.rect].name << ',' << c.vehicles << ',' << c.late << "\r\n";
    if (!f) throw std::runtime_error("error writing " + path);
}

}  // namespace wp2
