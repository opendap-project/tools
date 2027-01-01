"""odw image: build Blackbird OS images (blackbird os/image/) with mkosi in the image build VM.

- profiles: where a profile's definition and output are (from its mkosi.conf) and its inputs (blackbird's os/image/profiles.toml)
- build: the mkosi run in the VM, with the profile's inputs and the .building marker
- vm: the build VM (Lima) and its idle watcher
- cli: the command line (bin/odw-image runs `python -m odw.image`)
"""
