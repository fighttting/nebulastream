// Tests for wp2cpp without a framework. CHECK keeps working in Release builds (unlike assert).
#include <algorithm>
#include <cmath>
#include <cstdio>
#include <functional>
#include <iostream>
#include <limits>
#include <memory>
#include <random>
#include <set>
#include <string>
#include <vector>

#include "replayer.hpp"
#include "spatial_index.hpp"
#include "vbb_io.hpp"

using namespace wp2;

static int failures = 0, checks = 0;

#define CHECK(cond)                                                                    \
    do {                                                                               \
        ++checks;                                                                      \
        if (!(cond)) {                                                                 \
            ++failures;                                                                \
            std::cerr << __FILE__ << ":" << __LINE__ << ": CHECK failed: " #cond "\n"; \
        }                                                                              \
    } while (0)

template <class E, class F>
static bool throws(F f) {
    try {
        f();
    } catch (const E&) {
        return true;
    } catch (...) {
        return false;
    }
    return false;
}

static std::vector<Id> sorted(std::vector<Id> v) {
    std::sort(v.begin(), v.end());
    return v;
}

using Factory = std::function<std::unique_ptr<SpatialIndex>()>;

static std::vector<std::pair<std::string, Factory>> factories() {
    return {
        {"scan", [] { return std::make_unique<ScanIndex>(); }},
        {"grid0.001", [] { return std::make_unique<GridIndex>(0.001); }},
        {"grid0.01", [] { return std::make_unique<GridIndex>(0.01); }},
        {"grid0.1", [] { return std::make_unique<GridIndex>(0.1); }},
        {"grid1.0", [] { return std::make_unique<GridIndex>(1.0); }},
    };
}

// ---------- contract: every index behaves the same ----------
static void contract_tests() {
    for (auto& [name, make] : factories()) {
        std::cerr << "  contract " << name << "\n";
        auto idx = make();
        CHECK(idx->size() == 0);
        CHECK(idx->query(-180, 180, -90, 90).empty());

        idx->upsert(1, 13.4, 52.5);
        CHECK(idx->size() == 1);
        CHECK(sorted(idx->query(13.3, 13.5, 52.4, 52.6)) == std::vector<Id>{1});

        // Closed interval on all four edges and all four corners.
        CHECK(idx->query(13.4, 13.5, 52.4, 52.6).size() == 1);  // on west edge
        CHECK(idx->query(13.3, 13.4, 52.4, 52.6).size() == 1);  // on east edge
        CHECK(idx->query(13.3, 13.5, 52.5, 52.6).size() == 1);  // on south edge
        CHECK(idx->query(13.3, 13.5, 52.4, 52.5).size() == 1);  // on north edge
        CHECK(idx->query(13.4, 13.4, 52.5, 52.5).size() == 1);  // degenerate rectangle = the point
        // Just outside by one ulp on each side.
        CHECK(idx->query(std::nextafter(13.4, 99.0), 13.5, 52.4, 52.6).empty());
        CHECK(idx->query(13.3, std::nextafter(13.4, 0.0), 52.4, 52.6).empty());
        CHECK(idx->query(13.3, 13.5, std::nextafter(52.5, 99.0), 52.6).empty());
        CHECK(idx->query(13.3, 13.5, 52.4, std::nextafter(52.5, 0.0)).empty());
        // Inverted rectangle is empty.
        CHECK(idx->query(13.5, 13.3, 52.4, 52.6).empty());

        // Upsert moves; size stays 1.
        idx->upsert(1, 13.0, 52.0);
        CHECK(idx->size() == 1);
        CHECK(idx->query(13.3, 13.5, 52.4, 52.6).empty());
        CHECK(idx->query(12.9, 13.1, 51.9, 52.1).size() == 1);
        // Move within the same position / tiny move.
        idx->upsert(1, 13.0, 52.0);
        idx->upsert(1, 13.0000001, 52.0000001);
        CHECK(idx->size() == 1);
        CHECK(idx->query(13.0000001, 13.0000001, 52.0000001, 52.0000001).size() == 1);

        // Several points, negative coordinates, no duplicates.
        idx->upsert(2, -0.5, -0.5);
        idx->upsert(3, 0.0, 0.0);
        idx->upsert(4, 13.0, 52.0);
        CHECK(idx->size() == 4);
        CHECK(sorted(idx->query(-1, 0, -1, 0)) == (std::vector<Id>{2, 3}));
        CHECK(sorted(idx->query(-180, 180, -90, 90)) == (std::vector<Id>{1, 2, 3, 4}));

        // Remove, remove missing is a no-op.
        idx->remove(3);
        idx->remove(3);
        idx->remove(999);
        CHECK(idx->size() == 3);
        CHECK(sorted(idx->query(-1, 0, -1, 0)) == std::vector<Id>{2});
        idx->remove(1);
        idx->remove(2);
        idx->remove(4);
        CHECK(idx->size() == 0);
        CHECK(idx->query(-180, 180, -90, 90).empty());

        // Large ids (uint64 range) work.
        Id big = std::numeric_limits<Id>::max();
        idx->upsert(big, 1.0, 1.0);
        CHECK(idx->query(0, 2, 0, 2) == std::vector<Id>{big});

        // examined counts checked points; reset_stats clears.
        idx->reset_stats();
        CHECK(idx->examined == 0 && idx->cells_visited == 0);
    }
}

// ---------- scan / grid specific ----------
static void scan_tests() {
    ScanIndex s;
    for (Id i = 1; i <= 10; ++i) s.upsert(i, double(i), double(i));
    s.query(0, 1, 0, 1);
    s.query(0, 1, 0, 1);
    CHECK(s.examined == 20);
    CHECK(s.cells_visited == 0);
    // NaN is accepted and never inside.
    s.upsert(11, std::nan(""), 1.0);
    CHECK(s.query(-1e300, 1e300, -1e300, 1e300).size() == 10);
}

static void grid_tests() {
    CHECK(throws<std::invalid_argument>([] { GridIndex g(0.0); }));
    CHECK(throws<std::invalid_argument>([] { GridIndex g(-1.0); }));
    CHECK(throws<std::invalid_argument>([] { GridIndex g(std::nan("")); }));
    CHECK(throws<std::invalid_argument>([] { GridIndex g(std::numeric_limits<double>::infinity()); }));
    CHECK(throws<std::invalid_argument>([] { GridIndex g(-std::numeric_limits<double>::infinity()); }));

    GridIndex g(1.0);
    CHECK(throws<std::invalid_argument>([&] { g.upsert(1, std::nan(""), 0); }));
    CHECK(throws<std::overflow_error>([&] { g.upsert(1, std::numeric_limits<double>::infinity(), 0); }));
    CHECK(throws<std::overflow_error>([&] { g.upsert(1, 1e300, 0); }));
    CHECK(g.size() == 0 && g.cell_count() == 0);  // a failed upsert changes nothing

    // Cell assignment uses floor (negative coordinates go down).
    CHECK(g.cell_of(-0.5, 0.5) == (CellKey{-1, 0}));
    CHECK(g.cell_of(2.0, -2.0) == (CellKey{2, -2}));

    // Moves within a cell keep one cell; moves across cells delete the empty cell.
    g.upsert(1, 0.1, 0.1);
    g.upsert(1, 0.9, 0.9);
    CHECK(g.cell_count() == 1);
    g.upsert(1, 1.5, 0.5);
    CHECK(g.cell_count() == 1);
    CHECK(g.cell_of(1.5, 0.5) == (CellKey{1, 0}));
    g.upsert(2, 1.6, 0.6);
    g.remove(1);
    CHECK(g.cell_count() == 1);
    g.remove(2);
    CHECK(g.cell_count() == 0);

    // Interior cells are taken whole: a 5x5-cell query only examines border-cell points.
    GridIndex h(1.0);
    Id id = 1;
    for (int x = 0; x < 5; ++x)
        for (int y = 0; y < 5; ++y) h.upsert(id++, x + 0.5, y + 0.5);
    h.reset_stats();
    auto found = h.query(0.2, 4.8, 0.2, 4.8);
    CHECK(found.size() == 25);
    CHECK(h.examined == 16);  // 25 cells - 9 interior
    CHECK(h.cells_visited == 25);
    std::uint64_t grid_examined = h.examined;
    // Same answer when iterating over non-empty cells (range larger than cell count).
    h.reset_stats();
    CHECK(sorted(h.query(-1000, 1000, -1000, 1000)).size() == 25);
    CHECK(h.cells_visited == 25);

    // Grid examines no more points than scan.
    ScanIndex s;
    for (Id i = 1; i <= 25; ++i) s.upsert(i, (i % 5) + 0.5, (i / 5) + 0.5);
    s.query(0.2, 4.8, 0.2, 4.8);
    CHECK(s.examined == 25);
    CHECK(grid_examined < s.examined);

    // Tiny cell sizes: query range far bigger than the number of cells still works.
    GridIndex tiny(1e-9);
    tiny.upsert(1, 13.4, 52.5);
    tiny.upsert(2, 13.6, 52.5);
    CHECK(sorted(tiny.query(13.3, 13.5, 52.4, 52.6)) == std::vector<Id>{1});
}

// ---------- randomized differential test: grid vs scan ----------
static void differential_tests() {
    const std::vector<double> cell_sizes = {0.001, 0.01, 0.1, 1.0};
    for (unsigned seed = 1; seed <= 6; ++seed) {
        for (double cs : cell_sizes) {
            std::mt19937_64 rng(seed * 1000 + static_cast<unsigned>(cs * 1000));
            std::uniform_real_distribution<double> lon(13.0, 13.8), lat(52.3, 52.7), unit(0, 1);
            std::uniform_int_distribution<int> idpick(1, 300);
            // Grid-line coordinates: multiples of cs (on or next to cell borders).
            auto on_line = [&](double lo, double hi) {
                long k0 = static_cast<long>(std::ceil(lo / cs)), k1 = static_cast<long>(std::floor(hi / cs));
                if (k1 < k0) return lo;
                std::uniform_int_distribution<long> k(k0, k1);
                double v = k(rng) * cs;
                double r = unit(rng);
                return r < 0.2 ? std::nextafter(v, -1e9) : r < 0.4 ? std::nextafter(v, 1e9) : v;
            };
            auto coord = [&](bool is_lon) {
                double lo = is_lon ? 13.0 : 52.3, hi = is_lon ? 13.8 : 52.7;
                return unit(rng) < 0.3 ? on_line(lo, hi) : (is_lon ? lon(rng) : lat(rng));
            };

            ScanIndex scan;
            GridIndex grid(cs);
            std::vector<std::pair<double, double>> known;  // coordinates in use, reused as rect edges
            for (int step = 0; step < 3000; ++step) {
                double r = unit(rng);
                Id id = static_cast<Id>(idpick(rng));
                if (r < 0.6) {
                    double x = coord(true), y = coord(false);
                    if (cs >= 0.01 && unit(rng) < 0.3) {  // small move, often within the same cell
                        x += (unit(rng) - 0.5) * cs * 0.2;
                        y += (unit(rng) - 0.5) * cs * 0.2;
                    }
                    scan.upsert(id, x, y);
                    grid.upsert(id, x, y);
                    known.push_back({x, y});
                } else if (r < 0.8) {
                    scan.remove(id);
                    grid.remove(id);
                } else {
                    auto edge = [&](bool is_lon) {
                        double u = unit(rng);
                        if (u < 0.3 && !known.empty()) {
                            auto& p = known[rng() % known.size()];
                            return is_lon ? p.first : p.second;  // edge exactly on a point
                        }
                        return coord(is_lon);
                    };
                    double w = edge(true), e = edge(true), s = edge(false), n = edge(false);
                    if (unit(rng) < 0.9) {  // mostly proper rectangles, sometimes inverted
                        if (w > e) std::swap(w, e);
                        if (s > n) std::swap(s, n);
                    }
                    auto a = sorted(scan.query(w, e, s, n));
                    auto b = sorted(grid.query(w, e, s, n));
                    CHECK(a == b);
                    CHECK(std::adjacent_find(b.begin(), b.end()) == b.end());  // no duplicates
                    if (a != b) {
                        std::fprintf(stderr, "    seed %u cs %g rect %.17g %.17g %.17g %.17g: scan %zu grid %zu\n", seed, cs, w, e, s, n,
                                     a.size(), b.size());
                        return;
                    }
                }
                CHECK(scan.size() == grid.size());
            }
            CHECK(grid.examined <= scan.examined);
        }
    }
}

// ---------- replayer semantics ----------
static Row row(Id id, std::uint64_t batch, std::uint64_t update_ts, std::uint64_t state, double lon = 13.4, double lat = 52.5,
               bool has_delay = false, std::int64_t delay = 0) {
    Row r;
    r.id = id;
    r.ts = 1000 + batch;
    r.update_ts = update_ts;
    r.batch = batch;
    r.state = state;
    r.lon = lon;
    r.lat = lat;
    r.has_delay = has_delay;
    r.delay_s = delay;
    return r;
}

static Row boundary(std::uint64_t batch) { return row(0, batch, 1000 + batch, 0, 0, 0); }

struct Replay {
    std::vector<Match> matches;
    std::vector<Count> counts;
};

static Replay replay(const std::vector<Row>& rows, const Factory& make) {
    std::vector<Rect> rects = {{"A", 13.3, 13.5, 52.4, 52.6}, {"B", 0, 1, 0, 1}};
    auto idx = make();
    Replayer rp(rects, *idx);
    Replay out;
    for (const Row& r : rows) rp.process(r, out.matches, out.counts);
    return out;
}

static std::vector<Id> ids_in(const Replay& r, std::uint64_t batch, std::size_t rect) {
    std::vector<Id> v;
    for (const Match& m : r.matches)
        if (m.batch == batch && m.rect == rect) v.push_back(m.id);
    return v;
}

static void replayer_tests() {
    for (auto& [name, make] : factories()) {
        std::cerr << "  replayer " << name << "\n";
        // Current = kept batch == b and state 1; output per rectangle, ids ascending.
        auto r = replay({row(5, 1, 10, 1), row(3, 1, 10, 1), row(9, 1, 10, 2), boundary(1)}, make);
        CHECK(ids_in(r, 1, 0) == (std::vector<Id>{3, 5}));
        CHECK(r.counts.size() == 2 && r.counts[0].vehicles == 2 && r.counts[1].vehicles == 0);
        CHECK(r.counts[0].ts == 1001);

        // Equal version ignored (first wins); older ignored; greater update_ts wins over batch.
        r = replay({row(1, 1, 10, 1, 13.4, 52.5), row(1, 1, 10, 1, 0.5, 0.5), boundary(1)}, make);
        CHECK(ids_in(r, 1, 0) == std::vector<Id>{1});
        CHECK(ids_in(r, 1, 1).empty());
        r = replay({row(1, 1, 10, 1), boundary(1), row(1, 2, 9, 1), boundary(2)}, make);
        CHECK(ids_in(r, 2, 0).empty());  // batch-2 row has older update_ts: ignored, vehicle not current
        r = replay({row(1, 1, 10, 1), boundary(1), row(1, 2, 10, 1, 0.5, 0.5), boundary(2)}, make);
        CHECK(ids_in(r, 2, 1) == std::vector<Id>{1});  // same update_ts, higher batch: newer

        // Non-active state removes; absent vehicle is not current (evicted).
        r = replay({row(1, 1, 10, 1), row(2, 1, 10, 1), boundary(1), row(1, 2, 11, 2), boundary(2), boundary(3)}, make);
        CHECK(ids_in(r, 1, 0) == (std::vector<Id>{1, 2}));
        CHECK(ids_in(r, 2, 0).empty());
        CHECK(ids_in(r, 3, 0).empty());

        // Late: known and > 180 only.
        r = replay({row(1, 1, 10, 1, 13.4, 52.5, true, 181), row(2, 1, 10, 1, 13.4, 52.5, true, 180),
                    row(3, 1, 10, 1, 13.4, 52.5, false, 999), row(4, 1, 10, 1, 13.4, 52.5, true, -300), boundary(1)},
                   make);
        CHECK(r.counts[0].vehicles == 4 && r.counts[0].late == 1);
        CHECK(r.matches[0].id == 1 && r.matches[0].late);

        // Decreasing boundary is an error; a repeated boundary is allowed.
        CHECK(throws<std::runtime_error>([&] { replay({boundary(2), boundary(1)}, make); }));
        r = replay({row(1, 1, 10, 1), boundary(1), boundary(1)}, make);
        CHECK(r.counts.size() == 4 && r.counts[2].vehicles == 1);

        // A row of a later batch that arrives early is not reported until its own boundary.
        r = replay({row(1, 1, 10, 1), row(2, 2, 10, 1), boundary(1), boundary(2)}, make);
        CHECK(ids_in(r, 1, 0) == std::vector<Id>{1});
        CHECK(ids_in(r, 2, 0) == std::vector<Id>{2});

        // A late re-sent older row after the boundary does not resurrect a vehicle.
        r = replay({row(1, 1, 10, 1), boundary(1), row(1, 2, 12, 2), row(1, 1, 10, 1), boundary(2)}, make);
        CHECK(ids_in(r, 2, 0).empty());
    }
}

// ---------- IO ----------
static void io_tests() {
    Row r = JsonlRowParser(
                R"({"ID": 7, "TS": 100, "UPDATE_TS": 90, "BATCH": 2, "STATE": 1, "LON": 13.400425, "LAT": 52.539418, "DELAY_S": -60})", "t")
                .parse();
    CHECK(r.id == 7 && r.ts == 100 && r.update_ts == 90 && r.batch == 2 && r.state == 1);
    CHECK(r.lon == 13.400425 && r.lat == 52.539418);
    CHECK(r.has_delay && r.delay_s == -60);
    r = JsonlRowParser(R"({"delay_s":null,"lat":0.0,"lon":0.0,"state":0,"batch":1,"update_ts":5,"ts":5,"id":0,"extra":"x"})", "t").parse();
    CHECK(r.id == 0 && !r.has_delay);
    CHECK(throws<std::runtime_error>([] { JsonlRowParser(R"({"ID": 1})", "t").parse(); }));  // missing keys
    CHECK(throws<std::runtime_error>([] {
        JsonlRowParser(R"({"ID": 1.5, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 1, "LON": 0, "LAT": 0, "DELAY_S": null})", "t").parse();
    }));
    CHECK(throws<std::runtime_error>([] {
        JsonlRowParser(R"({"ID": -1, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 1, "LON": 0, "LAT": 0, "DELAY_S": null})", "t").parse();
    }));
    CHECK(throws<std::runtime_error>([] {
        JsonlRowParser(R"({"ID": 1, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": null, "LON": 0, "LAT": 0, "DELAY_S": null})", "t").parse();
    }));
    CHECK(throws<std::runtime_error>([] {
        JsonlRowParser(R"({"ID": 1, "ID": 2, "TS": 1, "UPDATE_TS": 1, "BATCH": 1, "STATE": 1, "LON": 0, "LAT": 0, "DELAY_S": null})", "t").parse();
    }));
}

int main() {
    std::cerr << "contract tests\n";
    contract_tests();
    std::cerr << "scan/grid tests\n";
    scan_tests();
    grid_tests();
    std::cerr << "differential tests\n";
    differential_tests();
    std::cerr << "replayer tests\n";
    replayer_tests();
    std::cerr << "io tests\n";
    io_tests();
    std::cout << checks << " checks, " << failures << " failures\n";
    return failures == 0 ? 0 : 1;
}
