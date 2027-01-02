//! The program as an operator runs it: a real process, called over the network.

#[cfg(test)]
mod support {
    use std::io::{Read, Write};
    use std::iter::repeat_with;
    use std::net::TcpStream;
    use std::process::{Child, Command, Output, Stdio};
    use std::time::Duration;

    use tokio::net::TcpSocket;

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

    /// A program that answers on this port, stopped at the end of the test, failed or not.
    pub(crate) struct Running {
        process: Child,
        pub(crate) port: u16,
    }

    impl Drop for Running {
        fn drop(&mut self) {
            self.process.kill().unwrap();
            self.process.wait().unwrap();
        }
    }

    pub(crate) fn port_of(socket: &TcpSocket) -> u16 {
        socket.local_addr().unwrap().port()
    }

    /// What the program writes when its port is taken: its own text, then the system's reason.
    const PORT_TAKEN: &str = "cannot listen on APP_HOST and APP_PORT: Address already in use";

    /// A free port, kept for the program: as long as the socket is open, the system gives the port
    /// to nobody who asks for any free one. The program names it, and can still listen on it: both
    /// sockets have `SO_REUSEADDR`, and this one never listens. Its address is not the program's
    /// own, since macOS (not tested) is said to refuse the same one twice.
    pub(crate) fn reserve_port() -> TcpSocket {
        let socket = TcpSocket::new_v4().unwrap();
        socket.set_reuseaddr(true).unwrap();
        socket.bind("0.0.0.0:0".parse().unwrap()).unwrap();
        socket
    }

    /// The program with these settings, once it answers on a port of its own.
    pub(crate) async fn start(arguments: &[&str], settings: &[(&str, &str)]) -> Running {
        start_on(repeat_with(reserve_port).take(5), arguments, settings)
            .await
            .unwrap_or_else(|reason| panic!("the program did not answer, and wrote:\n{reason}"))
    }

    /// The program on the first of these ports that nobody else has taken; or, when it does not
    /// start, what it wrote. It is started again for a taken port only.
    pub(crate) async fn start_on(
        ports: impl Iterator<Item = TcpSocket>,
        arguments: &[&str],
        settings: &[(&str, &str)],
    ) -> Result<Running, String> {
        let mut last_refusal = "no port to start on".to_owned();
        for reserved in ports {
            let port = port_of(&reserved);
            let process = program(arguments, settings)
                .env("APP_PORT", port.to_string())
                .spawn()
                .unwrap();
            let mut running = Running { process, port };
            if wait_for_answer(&mut running).await {
                return Ok(running);
            }
            last_refusal = stop_and_read_standard_error(running);
            if !last_refusal.contains(PORT_TAKEN) {
                break;
            }
        }
        Err(last_refusal)
    }

    /// Waits until the program answers (true), or until it stops or runs out of time (false).
    ///
    /// A program that names the reserved port itself could still answer in the place of ours,
    /// between the start of ours and its refusal; no test does that.
    async fn wait_for_answer(running: &mut Running) -> bool {
        for _ in 0..100 {
            tokio::time::sleep(Duration::from_millis(50)).await;
            // Little time, since a listener that never answers may have taken the port.
            let answer = request_within(Duration::from_millis(500), running.port, "/healthz");
            // Read after the answer, which was then another program's.
            if running.process.try_wait().unwrap().is_some() {
                return false;
            }
            if answer.is_ok_and(|answer| answer.starts_with("HTTP/1.1 200 ")) {
                return true;
            }
        }
        false
    }

    /// Stops the program, if it still runs, and reads what it wrote on standard error.
    pub(crate) fn stop_and_read_standard_error(mut running: Running) -> String {
        let mut standard_error = running.process.stderr.take().unwrap();
        drop(running);
        let mut text = String::new();
        standard_error.read_to_string(&mut text).unwrap();
        text
    }

    pub(crate) fn request(port: u16, address: &str) -> std::io::Result<String> {
        request_within(Duration::from_secs(5), port, address)
    }

    fn request_within(limit: Duration, port: u16, address: &str) -> std::io::Result<String> {
        let mut connection = TcpStream::connect(("127.0.0.1", port))?;
        connection.set_read_timeout(Some(limit))?;
        write!(
            connection,
            "GET {address} HTTP/1.1\r\nHost: localhost\r\nConnection: close\r\n\r\n"
        )?;
        let mut answer = String::new();
        connection.read_to_string(&mut answer)?;
        Ok(answer)
    }
}

/// How the tests start the program. A reserved port can still be taken by what names it itself.
#[cfg(test)]
mod starting {
    use std::iter::repeat_with;
    use std::net::TcpListener;

    use super::support::{NO_DATABASE, port_of, request, reserve_port, start_on};

    #[tokio::test]
    async fn a_port_taken_before_the_program_listens_is_replaced_by_another() {
        let reserved = reserve_port();
        let taken = TcpListener::bind(("127.0.0.1", port_of(&reserved))).unwrap();
        let ports = [reserved, reserve_port()].into_iter();

        let running = start_on(ports, &["serve"], &[("APP_DATABASE_URL", NO_DATABASE)])
            .await
            .unwrap();

        assert_ne!(running.port, taken.local_addr().unwrap().port());
        let alive = request(running.port, "/healthz").unwrap();
        assert!(alive.starts_with("HTTP/1.1 200 OK\r\n"), "{alive}");
    }

    #[tokio::test]
    async fn a_program_that_stops_for_another_reason_says_it_and_is_not_started_again() {
        let mut starts = 0;
        let ports = repeat_with(|| {
            starts += 1;
            reserve_port()
        })
        .take(2);

        let refused = start_on(ports, &["serve"], &[]).await.err().unwrap();

        assert!(
            refused.contains("APP_DATABASE_URL must be set to serve requests"),
            "{refused}"
        );
        assert_eq!(starts, 1);
    }
}

#[cfg(test)]
mod rust_r7 {
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::time::Duration;

    use serde_json::Value;

    use super::support::{NO_DATABASE, refusal, request, start};

    #[tokio::test]
    async fn the_process_serves_on_the_port_of_its_settings() {
        let running = start(&["-m", "app.serve"], &[("APP_DATABASE_URL", NO_DATABASE)]).await;

        let alive = request(running.port, "/healthz").unwrap();

        assert!(alive.starts_with("HTTP/1.1 200 OK\r\n"), "{alive}");
        assert!(alive.ends_with("\r\n\r\n{\"status\":\"ok\"}"), "{alive}");
        let ready = request(running.port, "/readyz").unwrap();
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
                vec![
                    ("APP_DATABASE_URL", NO_DATABASE),
                    ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://hunter2@collector"),
                ],
                "OTEL_EXPORTER_OTLP_ENDPOINT must hold no user and no password, which \
                 OTEL_EXPORTER_OTLP_HEADERS carries",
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

    /// HTTP/2 stays between the proxy and the client. A feature of a library may turn it on.
    #[tokio::test]
    async fn the_process_does_not_speak_http_2() {
        let running = start(&["serve"], &[("APP_DATABASE_URL", NO_DATABASE)]).await;

        let mut connection = TcpStream::connect(("127.0.0.1", running.port)).unwrap();
        connection
            .set_read_timeout(Some(Duration::from_secs(5)))
            .unwrap();
        // What a client says first, with empty settings.
        connection
            .write_all(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n\0\0\0\x04\0\0\0\0\0")
            .unwrap();
        let mut answer = [0; 9];
        let length = connection.read(&mut answer).unwrap_or(0);

        // An answer in HTTP/2 starts with a frame of settings.
        let answer = &answer[..length];
        assert!(
            answer.is_empty() || answer.starts_with(b"HTTP/1.1"),
            "{answer:?}"
        );
    }

    #[test]
    fn a_wrong_argument_is_refused() {
        assert_eq!(refusal(&["unknown"], &[]).0, Some(2));
        assert_eq!(refusal(&[], &[]).0, Some(2));
    }
}

#[cfg(test)]
mod rust_r25 {
    use std::fs::OpenOptions;
    use std::io::{Read, Write};
    use std::net::TcpListener;
    use std::os::unix::fs::OpenOptionsExt;
    use std::sync::mpsc::{Receiver, channel};
    use std::thread;
    use std::time::Duration;

    use serde_json::Value;
    use tokio::time::Instant;

    use super::support::{NO_DATABASE, refusal, request, start, stop_and_read_standard_error};

    /// The head and the body of a request to the collector.
    type Export = (String, Vec<u8>);

    /// The next export. The deadline is that of the whole test: other exports do not move it.
    fn next_export(received: &Receiver<Export>, deadline: Instant) -> Export {
        received
            .recv_timeout(deadline.saturating_duration_since(Instant::now()))
            .unwrap()
    }

    fn deadline() -> Instant {
        Instant::now() + Duration::from_secs(20)
    }

    /// What a process writes when it starts with these settings, then stops because its port is
    /// taken.
    fn lines_of_a_start(settings: &[(&str, &str)]) -> (String, Vec<Value>) {
        let taken = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = taken.local_addr().unwrap().port().to_string();
        let mut all = vec![("APP_DATABASE_URL", NO_DATABASE), ("APP_PORT", &port)];
        all.extend(settings);
        let (_, text) = refusal(&["serve"], &all);
        let lines = text
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        (text, lines)
    }

    #[test]
    fn a_wrong_line_of_the_password_file_is_reported_without_its_text() {
        let path = concat!(env!("CARGO_TARGET_TMPDIR"), "/wrong-password-file");
        // SQLx ignores a file that others may read.
        OpenOptions::new()
            .create(true)
            .write(true)
            .truncate(true)
            .mode(0o600)
            .open(path)
            .unwrap()
            .write_all(b"marker-7c1f\n")
            .unwrap();

        let (text, lines) = lines_of_a_start(&[("PGPASSFILE", path)]);

        assert!(!text.contains("marker-7c1f"), "{text}");
        assert!(
            lines
                .iter()
                .any(|line| line["logger"] == "sqlx_postgres::options::pgpass"),
            "{text}"
        );
    }

    #[test]
    fn a_variable_that_the_exporter_ignores_is_reported_without_its_value() {
        let (text, lines) = lines_of_a_start(&[
            ("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1"),
            ("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc"),
        ]);

        assert!(!text.contains("grpc"), "{text}");
        assert!(
            lines.iter().any(|line| line["level"] == "WARNING"
                && line["message"] == "Exporter.Config.InvalidEnvironmentVariable"),
            "{text}"
        );
    }

    /// A collector that accepts everything, and what it is sent.
    fn collector() -> (u16, Receiver<Export>) {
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
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            (
                "OTEL_EXPORTER_OTLP_ENDPOINT",
                &format!("http://127.0.0.1:{collector_port}"),
            ),
            ("OTEL_SERVICE_NAME", "example-service"),
            ("OTEL_BSP_SCHEDULE_DELAY", "100"),
            ("OTEL_METRIC_EXPORT_INTERVAL", "100"),
        ];
        let running = start(&["serve"], &settings).await;

        // A route that the start of the program does not call: what is exported is this request's.
        request(running.port, "/readyz?token=marker-7c1f").unwrap();

        let (mut has_traces, mut has_metrics) = (false, false);
        let deadline = deadline();
        while !(has_traces && has_metrics) {
            let (head, body) = next_export(&received, deadline);
            assert!(holds(&body, "example-service"), "{head}");
            assert!(!holds(&body, "marker-7c1f"), "{head}");
            has_traces |= head.starts_with("post /v1/traces ") && holds(&body, "GET /readyz");
            has_metrics |= head.starts_with("post /v1/metrics ")
                && holds(&body, "http.server.request.duration")
                && holds(&body, "/readyz");
        }

        let text = stop_and_read_standard_error(running);
        assert!(!text.contains("marker-7c1f"), "{text}");
        let lines: Vec<Value> = text
            .lines()
            .map(|line| serde_json::from_str(line).unwrap())
            .collect();
        assert!(
            lines.iter().any(|line| line["route"] == "/readyz"),
            "{text}"
        );
    }

    #[tokio::test]
    async fn the_sampler_and_the_level_of_the_settings_are_those_of_the_process() {
        let (collector_port, received) = collector();
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            ("APP_LOG_LEVEL", "WARNING"),
            (
                "OTEL_EXPORTER_OTLP_ENDPOINT",
                &format!("http://127.0.0.1:{collector_port}"),
            ),
            ("OTEL_TRACES_SAMPLER", "always_off"),
            ("OTEL_BSP_SCHEDULE_DELAY", "100"),
            ("OTEL_METRIC_EXPORT_INTERVAL", "100"),
        ];
        let running = start(&["serve"], &settings).await;

        // Not the route that the start of the program calls, as above.
        request(running.port, "/readyz").unwrap();

        // Once the request is measured, its span would come within these exports.
        let mut exports_with_the_request = 0;
        let deadline = deadline();
        while exports_with_the_request < 5 {
            let (head, body) = next_export(&received, deadline);
            assert!(head.starts_with("post /v1/metrics "), "{head}");
            if holds(&body, "http.server.request.duration") && holds(&body, "/readyz") {
                exports_with_the_request += 1;
            }
        }

        let text = stop_and_read_standard_error(running);
        assert!(!text.contains("app.access"), "{text}");
    }
}
