// Command golabegress forwards one TCP listener to one fixed destination. It
// gives the lab's index-mode sidecar access to the model runtime, and only
// to it, without joining it to the network that hosts other services. It is a
// raw TCP pipe: the restriction is the destination, not the HTTP paths.
//
// Configuration is environment-only and fixed at start:
//
//	EGRESS_LISTEN   listen address, for example ":18080"
//	EGRESS_TARGET   destination host:port, for example "jina-hf-runtime:8080"
package main

import (
	"context"
	"errors"
	"io"
	"log"
	"net"
	"os"
	"os/signal"
	"sync"
	"syscall"
	"time"
)

func main() {
	listen, target := os.Getenv("EGRESS_LISTEN"), os.Getenv("EGRESS_TARGET")
	if listen == "" || target == "" {
		log.Fatal("EGRESS_LISTEN and EGRESS_TARGET are required")
	}
	ctx, stop := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer stop()
	if err := serve(ctx, listen, target); err != nil {
		log.Fatal(err)
	}
}

func serve(ctx context.Context, listen, target string) error {
	listener, err := net.Listen("tcp", listen)
	if err != nil {
		return err
	}
	go func() {
		<-ctx.Done()
		_ = listener.Close()
	}()
	log.Printf("forwarding %s -> %s", listener.Addr(), target)
	var wg sync.WaitGroup
	defer wg.Wait()
	for {
		conn, err := listener.Accept()
		if err != nil {
			if ctx.Err() != nil || errors.Is(err, net.ErrClosed) {
				return nil
			}
			log.Printf("accept: %v", err)
			continue
		}
		wg.Add(1)
		go func() {
			defer wg.Done()
			forward(ctx, conn, target)
		}()
	}
}

func forward(ctx context.Context, client net.Conn, target string) {
	defer client.Close()
	upstream, err := net.DialTimeout("tcp", target, 10*time.Second)
	if err != nil {
		log.Printf("dial %s: %v", target, err)
		return
	}
	defer upstream.Close()
	// Shutdown closes idle forwarded connections so the forwarder leaves the
	// production network promptly.
	stop := context.AfterFunc(ctx, func() {
		_ = client.Close()
		_ = upstream.Close()
	})
	defer stop()
	done := make(chan struct{}, 2)
	pipe := func(dst, src net.Conn) {
		_, _ = io.Copy(dst, src)
		if tcp, ok := dst.(*net.TCPConn); ok {
			_ = tcp.CloseWrite()
		}
		done <- struct{}{}
	}
	go pipe(upstream, client)
	go pipe(client, upstream)
	<-done
	<-done
}
