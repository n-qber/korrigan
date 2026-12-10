{ pkgs ? import <nixpkgs> { } }:
pkgs.mkShell {
  packages = [
    # numpy + h5py run the YAMNet music/speech classifier (optional at runtime)
    (pkgs.python3.withPackages (ps: [ ps.pygobject3 ps.pycairo ps.numpy ps.h5py ]))
    pkgs.gtk3
    pkgs.gobject-introspection
  ];
  # pw-record comes from the system PipeWire, so its version matches the running server.
}
