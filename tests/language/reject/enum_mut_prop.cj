enum Signal {
    Stop | Go
    mut prop active: Bool {
        get() { true }
        set(value) { _ = value }
    }
}
