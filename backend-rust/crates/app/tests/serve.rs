//! The program as an operator runs it: a real process, called over the network.

#[cfg(test)]
mod rust_r7 {
    use std::io::{Read, Write};
    use std::net::{TcpListener, TcpStream};
    use std::process::{Child, Command, Output, Stdio};
    use std::time::Duration;

    const NO_DATABASE: &str = "postgresql://hunter2@127.0.0.1:1/none";

    /// The program with these settings and no other: those of the machine are left out.
    fn program(arguments: &[&str], settings: &[(&str, &str)]) -> Command {
        let mut command = Command::new(env!("CARGO_BIN_EXE_app"));
        command
            .args(arguments)
            .env_clear()
            .envs(settings.iter().copied())
            .stderr(Stdio::piped());
        command
    }

    fn refusal(arguments: &[&str], settings: &[(&str, &str)]) -> (Option<i32>, String) {
        let Output { status, stderr, .. } = program(arguments, settings).output().unwrap();
        (status.code(), String::from_utf8(stderr).unwrap())
    }

    /// Stops the process at the end of the test, failed or not.
    struct Running(Child);

    impl Drop for Running {
        fn drop(&mut self) {
            self.0.kill().unwrap();
            self.0.wait().unwrap();
        }
    }

    fn request(port: u16, address: &str) -> std::io::Result<String> {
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

    #[tokio::test]
    async fn the_process_serves_on_the_port_of_its_settings() {
        // Free when asked; the process takes it a moment later.
        let free = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = free.local_addr().unwrap().port();
        drop(free);
        let settings = [
            ("APP_DATABASE_URL", NO_DATABASE),
            ("APP_PORT", &port.to_string()),
        ];
        let _running = Running(program(&["-m", "app.serve"], &settings).spawn().unwrap());

        let mut alive = request(port, "/healthz");
        for _ in 0..100 {
            if alive.is_ok() {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
            alive = request(port, "/healthz");
        }

        let alive = alive.unwrap();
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
            (vec![], "APP_DATABASE_URL must be set to serve requests\n"),
            (
                vec![("APP_DATABASE_URL", NO_DATABASE), ("APP_PORT", "hunter2")],
                "APP_PORT must ",
            ),
            (
                vec![("APP_DATABASE_URL", "mysql://hunter2@localhost/shop")],
                "APP_DATABASE_URL must be the address of a PostgreSQL database\n",
            ),
            (
                vec![("APP_DATABASE_URL", NO_DATABASE), ("APP_PORT", &port)],
                "cannot listen on APP_HOST and APP_PORT: ",
            ),
        ] {
            let (code, text) = refusal(&["serve"], &settings);

            assert_eq!(code, Some(1), "{text}");
            assert!(text.starts_with(reason), "{text}");
            assert_eq!(text.lines().count(), 1, "{text}");
            assert!(!text.contains("hunter2"), "{text}");
        }
    }

    #[test]
    fn a_wrong_argument_is_refused() {
        assert_eq!(refusal(&["unknown"], &[]).0, Some(2));
        assert_eq!(refusal(&[], &[]).0, Some(2));
    }
}
