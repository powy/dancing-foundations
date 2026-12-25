//! The program as an operator runs it: a real process, called over the network.

#[cfg(test)]
mod support {
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::process::{Child, Command, Output, Stdio};
    use std::time::Duration;

    pub(crate) const NO_DATABASE: &str = "postgresql://hunter2@127.0.0.1:1/none";

    /// The program with these settings and no other: those of the machine are left out.
    pub(crate) fn program(arguments: &[&str], settings: &[(&str, &str)]) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_app"));
        command
            .args(arguments)
            .env_clear()
            .envs(settings.iter().copied())
            .stderr(Stdio::piped());
        command
    }

    pub(crate) fn refusal(arguments: &[&str], settings: &[(&str, &str)]) -> (Option<i32>, String) {
        let Output { status, stderr, .. } = program(arguments, settings).output().unwrap();
        (status.code(), String::from_utf8(stderr).unwrap())
    }

    /// Stops the process at the end of the test, failed or not.
    pub(crate) struct Running(pub(crate) Child);

    impl Drop for Running {
        fn drop(&mut self) {
            self.0.kill().unwrap();
            self.0.wait().unwrap();
        }
    }

    /// Free when asked; the process takes it a moment later.
    pub(crate) fn free_port() -> u16 {
        let free = TcpListener::bind("127.0.0.1:0").unwrap();
        free.local_addr().unwrap().port()
    }

    pub(crate) fn request(port: u16, address: &str) -> std::io::Result<String> {
        let mut connection = TcpStream::connect(("127.0.0.1", port))?;
        connection.set_read_timeout(Some(Duration::from_secs(5)))?;
        write!(
            connection,
            "GET {address} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        )?;
        let mut answer = String::new();
        connection.read_to_string(&mut answer)?;
        Ok(answer)
    }

    /// The answer of a process that is starting.
    pub(crate) async fn first_answer(port: u16, address: &str) -> String {
        for _ in 0..100 {
            if let Ok(answer) = request(port, address) {
                return answer;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        request(port, address).unwrap()
    }
}

#[cfg(test)]
mod rust_r7 {
    use std::net::TcpListener;

    use serde_json::Value;

    use super::support::{
        NO_DATABASE, Running, first_answer, free_port, program, refusal, request,
    };

    #[tokio::test]
    async fn the_process_serves_on_the_port_of_its_settings() {
        let port = free_port();
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            ("APP_PORT", &port.to_string()),
        ];
        let _running = Running(program(&["-m", "app.serve"], &settings).spawn().unwrap());

        let alive = first_answer(port, "/healthz").await;

        assert!(alive.starts_with("HTTP/1.1 200 OK\r\n"), "{alive}");
        assert!(alive.ends_with("\r\n\r\n{\"status\":\"ok\"}"), "{alive}");
        let ready = request(port, "/readyz").unwrap();
        assert!(ready.starts_with("HTTP/1.1 503 "), "{ready}");
    }

    #[test]
    fn a_process_that_cannot_start_says_why_on_one_line() {
        let taken = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = taken.local_addr().unwrap().port().to_string();
        for (settings, reason) in [
            (vec![], "APP_DATABASE_URL must be set to serve requests"),
            (
                vec![("APP_DATABASE_URL", NO_DATABASE), ("APP_PORT", "hunter2")],
                "APP_PORT must ",
            ),
            (
                vec![("APP_DATABASE_URL", "mysql://hunter2@localhost/shop")],
                "APP_DATABASE_URL must be the address of a PostgreSQL database",
            ),
            (
                vec![
                    ("APP_DATABASE_URL", NO_DATABASE),
                    ("OTEL_EXPORTER_OTLP_ENDPOINT", "grpc://hunter2:4317"),
                ],
                "OTEL_EXPORTER_OTLP_ENDPOINT must be an address in http or https",
            ),
            (
                vec![("APP_DATABASE_URL", NO_DATABASE), ("APP_PORT", &port)],
                "cannot listen on APP_HOST and APP_PORT: ",
            ),
        ] {
            let (code, text) = refusal(&["serve"], &settings);

            assert_eq!(code, Some(1), "{text}");
            assert_eq!(text.lines().count(), 1, "{text}");
            assert!(!text.contains("hunter2"), "{text}");
            let line: Value = serde_json::from_str(&text).unwrap();
            assert_eq!(line["level"], "CRITICAL");
            let message = line["message"].as_str().unwrap();
            assert!(message.starts_with(reason), "{message}");
        }
    }

    #[test]
    fn a_wrong_argument_is_refused() {
        assert_eq!(refusal(&["unknown"], &[]).0, Some(2));
        assert_eq!(refusal(&[], &[]).0, Some(2));
    }
}

#[cfg(test)]
mod rust_r25 {
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::sync::mpsc::{Receiver, channel};
    use std::thread;
    use std::time::Duration;

    use serde_json::Value;

    use super::support::{NO_DATABASE, Running, first_answer, free_port, program};

    /// A collector that accepts everything, and what it is sent: the head and the body of each
    /// request.
    fn collector() -> (u16, Receiver<(String, Vec<u8>)>) {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let (sender, received) = channel();
        thread::spawn(move || {
            for connection in listener.incoming() {
                let mut connection = connection.unwrap();
                let mut head = Vec::new();
                while !head.ends_with(b"\r\n\r\n") {
                    let mut byte = [0];
                    if connection.read_exact(&mut byte).is_err() {
                        break;
                    }
                    head.push(byte[0]);
                }
                let head = String::from_utf8(head).unwrap().to_ascii_lowercase();
                let length = head
                    .lines()
                    .find_map(|line| line.strip_prefix("content-length: "))
                    .map_or(0, |length| length.parse().unwrap());
                let mut body = vec![0; length];
                connection.read_exact(&mut body).unwrap();
                connection
                    .write_all(b"HTTP/1.1 200 OK\r\ncontent-length: 0\r\nconnection: close\r\n\r\n")
                    .unwrap();
                if sender.send((head, body)).is_err() {
                    return;
                }
            }
        });
        (port, received)
    }

    fn holds(body: &[u8], text: &str) -> bool {
        body.windows(text.len()).any(|part| part == text.as_bytes())
    }

    #[tokio::test]
    async fn the_traces_and_the_metrics_go_to_the_endpoint_and_the_logs_to_standard_error() {
        let (collector_port, received) = collector();
        let port = free_port();
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            ("APP_PORT", &port.to_string()),
            (
                "OTEL_EXPORTER_OTLP_ENDPOINT",
                &format!("http://127.0.0.1:{collector_port}"),
            ),
            ("OTEL_SERVICE_NAME", "example-service"),
            ("OTEL_BSP_SCHEDULE_DELAY", "100"),
            ("OTEL_METRIC_EXPORT_INTERVAL", "100"),
        ];
        let mut running = Running(program(&["serve"], &settings).spawn().unwrap());
        let mut standard_error = running.0.stderr.take().unwrap();

        first_answer(port, "/healthz?token=marker-7c1f").await;

        let (mut has_traces, mut has_metrics) = (false, false);
        while !(has_traces && has_metrics) {
            let (head, body) = received.recv_timeout(Duration::from_secs(20)).unwrap();
            assert!(holds(&body, "example-service"), "{head}");
            assert!(!holds(&body, "marker-7c1f"), "{head}");
            has_traces |= head.starts_with("post /v1/traces ") && holds(&body, "GET /healthz");
            has_metrics |= head.starts_with("post /v1/metrics ")
                && holds(&body, "http.server.request.duration");
        }

        drop(running);
        let mut text = String::new();
        standard_error.read_to_string(&mut text).unwrap();
        assert!(!text.contains("marker-7c1f"), "{text}");
        let lines: Vec<Value> = text
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert!(
            lines.iter().any(|line| line["route"] == "/healthz"),
            "{text}"
        );
    }

    #[tokio::test]
    async fn the_sampler_and_the_level_of_the_settings_are_those_of_the_process() {
        let (collector_port, received) = collector();
        let port = free_port();
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            ("APP_PORT", &port.to_string()),
            ("APP_LOG_LEVEL", "WARNING"),
            (
                "OTEL_EXPORTER_OTLP_ENDPOINT",
                &format!("http://127.0.0.1:{collector_port}"),
            ),
            ("OTEL_TRACES_SAMPLER", "always_off"),
            ("OTEL_BSP_SCHEDULE_DELAY", "100"),
            ("OTEL_METRIC_EXPORT_INTERVAL", "100"),
        ];
        let mut running = Running(program(&["serve"], &settings).spawn().unwrap());
        let mut standard_error = running.0.stderr.take().unwrap();

        first_answer(port, "/healthz").await;

        // Once the request is measured, its span would come within these exports.
        let mut exports_with_the_request = 0;
        while exports_with_the_request < 5 {
            let (head, body) = received.recv_timeout(Duration::from_secs(20)).unwrap();
            assert!(head.starts_with("post /v1/metrics "), "{head}");
            if holds(&body, "http.server.request.duration") {
                exports_with_the_request += 1;
            }
        }

        drop(running);
        let mut text = String::new();
        standard_error.read_to_string(&mut text).unwrap();
        assert!(!text.contains("app.access"), "{text}");
    }
}
