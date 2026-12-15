package probe_invariant

// doc: language.generic.8-泛型子类型关系.8-2-型变-用户自定义类型不变
// error: expected 'Class-Box<Class-Parent>', found 'Class-Box<Class-Child>'
open class Parent {}
class Child <: Parent {}
class Box<T> {}

main() {
    let b: Box<Parent> = Box<Child>()
    println(b is Box<Parent>)
}
