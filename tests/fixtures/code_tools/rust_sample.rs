// Sample Rust file for code tool tests.

mod util;

// TODO: add error handling
struct Point {
    x: i32,
}

struct LoudPoint {
    point: Point,
}

// FIXME: use generics
impl Point {
    fn new(x: i32) -> Point {
        Point { x }
    }

    fn area(&self) -> f64 {
        0.0
    }
}

impl LoudPoint {
    fn area(&self) -> f64 {
        0.0
    }
}

trait Shape {
    fn area(&self) -> f64;
}

fn main() {
    // TODO: print the area
    let p = Point::new(1);
    println!("area: {}", p.area());
}

fn do_work() -> f64 {
    0.0
}

fn long_work() {
    let mut sum = 0;
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    for _ in 0..10 {
        sum += 1;
    }
    println!("sum: {}", sum);
}

fn short_work() {
    let x = 1;
    let y = 2;
    let z = x + y;
}

enum Color {
    Red,
    Blue,
}

fn helper() -> Result<(), std::io::Error> {
    Ok(())
}
