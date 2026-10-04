package main

import (
	"context"
	"io"
	"net"
	"testing"
	"time"
)

func TestForwardsBothDirectionsToTheFixedTarget(t *testing.T) {
	target, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer target.Close()
	go func() {
		conn, err := target.Accept()
		if err != nil {
			return
		}
		defer conn.Close()
		buf := make([]byte, 4)
		_, _ = io.ReadFull(conn, buf)
		_, _ = conn.Write(append([]byte("echo:"), buf...))
	}()
	probe, _ := net.Listen("tcp", "127.0.0.1:0")
	listen := probe.Addr().String()
	probe.Close()
	ctx, cancel := context.WithCancel(t.Context())
	served := make(chan error, 1)
	go func() { served <- serve(ctx, listen, target.Addr().String()) }()
	var client net.Conn
	for i := 0; i < 50; i++ {
		if client, err = net.Dial("tcp", listen); err == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err != nil {
		t.Fatal(err)
	}
	_, _ = client.Write([]byte("ping"))
	_ = client.(*net.TCPConn).CloseWrite()
	got, _ := io.ReadAll(client)
	client.Close()
	if string(got) != "echo:ping" {
		t.Fatalf("got %q", got)
	}
	cancel()
	if err := <-served; err != nil {
		t.Fatal(err)
	}
}

func TestShutdownClosesIdleConnections(t *testing.T) {
	target, _ := net.Listen("tcp", "127.0.0.1:0")
	defer target.Close()
	go func() {
		conn, err := target.Accept()
		if err == nil {
			defer conn.Close()
			_, _ = io.Copy(io.Discard, conn) // idle: never closes on its own
		}
	}()
	probe, _ := net.Listen("tcp", "127.0.0.1:0")
	listen := probe.Addr().String()
	probe.Close()
	ctx, cancel := context.WithCancel(t.Context())
	served := make(chan error, 1)
	go func() { served <- serve(ctx, listen, target.Addr().String()) }()
	var client net.Conn
	var err error
	for i := 0; i < 50; i++ {
		if client, err = net.Dial("tcp", listen); err == nil {
			break
		}
		time.Sleep(20 * time.Millisecond)
	}
	if err != nil {
		t.Fatal(err)
	}
	defer client.Close()
	_, _ = client.Write([]byte("x"))
	time.Sleep(50 * time.Millisecond)
	cancel()
	select {
	case err := <-served:
		if err != nil {
			t.Fatal(err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("forwarder did not exit with an idle connection open")
	}
}
