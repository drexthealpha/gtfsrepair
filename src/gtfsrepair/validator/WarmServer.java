package org.mobilitydata.gtfsvalidator.cli;

import com.beust.jcommander.JCommander;
import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.io.Writer;
import java.net.InetAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.mobilitydata.gtfsvalidator.runner.ApplicationType;
import org.mobilitydata.gtfsvalidator.runner.ValidationRunner;
import org.mobilitydata.gtfsvalidator.util.VersionResolver;

/**
 * The command line of gtfs-validator 9.0.0, kept in one JVM so later runs start warm.
 *
 * <p>It listens on a free port of the loopback address and prints "port N". Each connection
 * sends one line: the command line arguments of one run, separated by tab characters. The run
 * takes the steps of Main.main (parse the arguments, check them, a new ValidationRunner, run)
 * and the reply is one line "done STATUS". Runs on separate connections go on at the same time.
 */
public final class WarmServer {
  private WarmServer() {}

  public static void main(String[] unused) throws IOException {
    ServerSocket server = new ServerSocket(0, 50, InetAddress.getLoopbackAddress());
    System.out.println("port " + server.getLocalPort());
    System.out.flush();
    ExecutorService workers = Executors.newCachedThreadPool();
    while (true) {
      Socket client = server.accept();
      workers.submit(() -> serve(client));
    }
  }

  private static void serve(Socket client) {
    try (client;
        BufferedReader in =
            new BufferedReader(
                new InputStreamReader(client.getInputStream(), StandardCharsets.UTF_8));
        Writer out = new OutputStreamWriter(client.getOutputStream(), StandardCharsets.UTF_8)) {
      String line = in.readLine();
      out.write("done " + (line == null ? "empty" : run(line)) + "\n");
      out.flush();
    } catch (IOException e) {
      // The caller sees the closed connection and runs the command line instead.
    }
  }

  private static String run(String line) {
    try {
      Arguments args = new Arguments();
      new JCommander(args).parse(line.split("\t"));
      if (!args.validate()) {
        return "invalid";
      }
      ValidationRunner runner = new ValidationRunner(new VersionResolver(ApplicationType.CLI));
      return String.valueOf(runner.run(args.toConfig()));
    } catch (Exception | OutOfMemoryError e) {
      return "failed " + e.getClass().getSimpleName();
    }
  }
}
