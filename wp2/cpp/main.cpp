// wp2cpp: standalone C++ replay of the LATEST BY rectangle query (mirror of wp2/tools/latest_by.py).
//
//   wp2cpp --stream data/L/vbb_updates.jsonl --rects data/rectangles.csv --out out/L --index scan|grid [--cell-size 0.01]
//   wp2cpp --stream ... --rects ... --index grid --cell-size 0.01 --bench 5 [--header]
//
// Bench mode replays the parsed stream N times without writing files. Each run does two passes over
// fresh state: an untimed pass gives total_ms, a pass with steady_clock around every index call gives
// upsert_ms / remove_ms / query_ms (so total_ms carries no timer overhead). Per-run lines go to stderr;
// stdout gets one CSV line with medians (plus the CSV header with --header).
#include <algorithm>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

#include "replayer.hpp"
#include "spatial_index.hpp"
#include "vbb_io.hpp"

namespace {

using namespace wp2;

struct Args {
    std::string stream, rects, out, index = "scan";
    bool has_cell_size = false;
    double cell_size = 0.01;
    int bench = 0;
    bool header = false;
};

[[noreturn]] void usage(const std::string& error) {
    std::cerr << "error: " << error << "\n"
              << "usage: wp2cpp --stream FILE.jsonl --rects rectangles.csv (--out DIR | --bench N [--header])\n"
              << "              [--index scan|grid] [--cell-size DEG]\n";
    std::exit(2);
}

Args parse_args(int argc, char** argv) {
    Args a;
    for (int i = 1; i < argc; ++i) {
        std::string k = argv[i];
        auto value = [&]() -> std::string {
            if (i + 1 >= argc) usage(k + " needs a value");
            return argv[++i];
        };
        if (k == "--stream") a.stream = value();
        else if (k == "--rects") a.rects = value();
        else if (k == "--out") a.out = value();
        else if (k == "--index") a.index = value();
        else if (k == "--cell-size") {
            std::string v = value();
            char* end = nullptr;
            a.cell_size = std::strtod(v.c_str(), &end);
            if (end == v.c_str() || *end != '\0') usage("--cell-size is not a number: " + v);
            if (!std::isfinite(a.cell_size)) usage("--cell-size must be finite");
            if (!(a.cell_size > 0)) usage("--cell-size must be > 0");
            a.has_cell_size = true;
        } else if (k == "--bench") {
            std::string v = value();
            char* end = nullptr;
            long n = std::strtol(v.c_str(), &end, 10);
            if (end == v.c_str() || *end != '\0' || n < 1) usage("--bench needs a positive integer");
            a.bench = static_cast<int>(n);
        } else if (k == "--header") a.header = true;
        else usage("unknown argument " + k);
    }
    if (a.stream.empty()) usage("--stream is required");
    if (a.rects.empty()) usage("--rects is required");
    if (std::filesystem::path(a.stream).extension() != ".jsonl") usage("--stream must be a .jsonl file (CSV input is not supported)");
    if (a.index != "scan" && a.index != "grid") usage("--index must be scan or grid");
    if (a.bench == 0 && a.out.empty()) usage("--out is required unless --bench is given");
    return a;
}

std::unique_ptr<SpatialIndex> make_index(const Args& a) {
    if (a.index == "grid") return std::make_unique<GridIndex>(a.cell_size);
    return std::make_unique<ScanIndex>();
}

struct RunResult {
    double total_ms = 0, upsert_ms = 0, remove_ms = 0, query_ms = 0;
    OpStats ops;
    std::uint64_t examined = 0, cells_visited = 0;
    std::size_t final_size = 0, memory_bytes = 0, matches = 0, snapshots = 0;
};

RunResult run_once(const Args& a, const std::vector<Row>& rows, const std::vector<Rect>& rects) {
    RunResult r;
    {  // untimed pass: total time only
        auto index = make_index(a);
        Replayer replayer(rects, *index, false);
        std::vector<Match> matches;
        std::vector<Count> counts;
        auto t0 = std::chrono::steady_clock::now();
        for (const Row& row : rows) replayer.process(row, matches, counts);
        auto t1 = std::chrono::steady_clock::now();
        r.total_ms = std::chrono::duration<double, std::milli>(t1 - t0).count();
    }
    auto index = make_index(a);  // instrumented pass: per-operation times and counters
    Replayer replayer(rects, *index, true);
    std::vector<Match> matches;
    std::vector<Count> counts;
    for (const Row& row : rows) replayer.process(row, matches, counts);
    r.ops = replayer.stats();
    r.upsert_ms = r.ops.upsert_ns / 1e6;
    r.remove_ms = r.ops.remove_ns / 1e6;
    r.query_ms = r.ops.query_ns / 1e6;
    r.examined = index->examined;
    r.cells_visited = index->cells_visited;
    r.final_size = index->size();
    r.memory_bytes = index->memory_bytes();
    r.matches = matches.size();
    r.snapshots = rects.empty() ? 0 : counts.size() / rects.size();
    return r;
}

double median(std::vector<double> v) {
    std::sort(v.begin(), v.end());
    std::size_t n = v.size();
    return n % 2 ? v[n / 2] : (v[n / 2 - 1] + v[n / 2]) / 2;
}

const char* CSV_HEADER =
    "stream,index,cell_size,run,rows,snapshots,total_ms,upsert_ms,remove_ms,query_ms,"
    "upserts,removes,queries,examined,cells_visited,final_size,peak_size,memory_bytes,matches";

void print_csv(std::ostream& out, const Args& a, const std::string& run, std::size_t rows, const RunResult& r) {
    char times[160];
    std::snprintf(times, sizeof times, "%.3f,%.3f,%.3f,%.3f", r.total_ms, r.upsert_ms, r.remove_ms, r.query_ms);
    std::string cell;
    if (a.index == "grid") {
        char buf[64];
        auto res = std::to_chars(buf, buf + sizeof buf, a.cell_size);  // shortest round-trip form
        cell.assign(buf, res.ptr);
    }
    out << a.stream << ',' << a.index << ',' << cell << ',' << run << ',' << rows << ',' << r.snapshots << ',' << times << ','
        << r.ops.upserts << ',' << r.ops.removes << ',' << r.ops.queries << ',' << r.examined << ',' << r.cells_visited << ','
        << r.final_size << ',' << r.ops.peak_size << ',' << r.memory_bytes << ',' << r.matches << '\n';
}

int bench(const Args& a, const std::vector<Row>& rows, const std::vector<Rect>& rects) {
    std::vector<RunResult> runs;
    std::cerr << CSV_HEADER << '\n';
    for (int i = 0; i < a.bench; ++i) {
        runs.push_back(run_once(a, rows, rects));
        print_csv(std::cerr, a, std::to_string(i + 1), rows.size(), runs.back());
        const RunResult& f = runs.front();
        const RunResult& l = runs.back();
        if (l.examined != f.examined || l.matches != f.matches || l.ops.upserts != f.ops.upserts)
            throw std::runtime_error("runs are not deterministic");
    }
    RunResult m = runs.front();  // counters are identical across runs (checked above)
    auto med = [&](double RunResult::*field) {
        std::vector<double> v;
        for (const RunResult& r : runs) v.push_back(r.*field);
        return median(v);
    };
    m.total_ms = med(&RunResult::total_ms);
    m.upsert_ms = med(&RunResult::upsert_ms);
    m.remove_ms = med(&RunResult::remove_ms);
    m.query_ms = med(&RunResult::query_ms);
    if (a.header) std::cout << CSV_HEADER << '\n';
    print_csv(std::cout, a, "median", rows.size(), m);
    return 0;
}

}  // namespace

int main(int argc, char** argv) {
    Args a = parse_args(argc, argv);
    try {
        std::vector<Rect> rects = read_rectangles(a.rects);
        std::vector<Row> rows = read_jsonl(a.stream);
        if (a.bench > 0) return bench(a, rows, rects);

        auto index = make_index(a);
        Replayer replayer(rects, *index);
        std::vector<Match> matches;
        std::vector<Count> counts;
        for (const Row& row : rows) replayer.process(row, matches, counts);

        std::filesystem::create_directories(a.out);
        write_matches((std::filesystem::path(a.out) / "matches.csv").string(), rects, matches);
        write_counts((std::filesystem::path(a.out) / "counts.csv").string(), rects, counts);
        std::cout << (rects.empty() ? 0 : counts.size() / rects.size()) << " snapshots, " << matches.size()
                  << " matches, index=" << a.index << " -> " << a.out << '\n';
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "error: " << e.what() << '\n';
        return 1;
    }
}
