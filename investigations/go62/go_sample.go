package main

import "fmt"

// TODO: add error handling
type Greeter struct {
	name string
}

type LoudGreeter struct {
	Greeter
}

func (g Greeter) Greet() string {
	// FIXME: use context
	return "hello " + g.name
}

func main() {
	g := Greeter{name: "world"}
	fmt.Println(g.Greet())
}
