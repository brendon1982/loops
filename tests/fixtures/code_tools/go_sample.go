package main

import "fmt"

// TODO: add error handling
type Greeter struct {
	name string
}

type LoudGreeter struct {
	Greeter
}

// FIXME: use context
func (g Greeter) Greet() string {
	return "héllo " + g.name
}

func (g LoudGreeter) Greet() string {
	return fmt.Sprintf("HELLO %s", g.name)
}

func main() {
	g := Greeter{name: "wörld"}
	fmt.Println(g.Greet())
	if err := doWork(); err != nil {
		fmt.Println("error:", err)
	}
}

func doWork() error {
	return nil
}